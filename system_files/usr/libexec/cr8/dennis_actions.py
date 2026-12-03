"""Actions Dennis can take on the user's behalf.

Every action that changes the system (installing an app, adding a web app)
is marked as needing confirmation. The caller (the chat window or the
terminal chat) must show the user what will happen and only call
``execute`` after the user agrees. Read-only actions run straight away.
"""

import os
import re
import shutil
import subprocess
from urllib.parse import urlparse

FLATHUB_REPO = "https://dl.flathub.org/repo/flathub.flatpakrepo"
APP_ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*(\.[A-Za-z0-9_-]+){2,}$")
APPS_DIR = os.path.join(
    os.environ.get("XDG_DATA_HOME", os.path.expanduser("~/.local/share")), "applications"
)

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "find_app",
            "description": (
                "Search Flathub (the CR8OS app store) for desktop apps by name or purpose. "
                "Always call this before install_app to get the exact app ID."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "App name or what it does, e.g. 'gimp' or 'video editor'"}
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "install_app",
            "description": "Download and install a desktop app from Flathub. The user is asked to confirm first.",
            "parameters": {
                "type": "object",
                "properties": {
                    "app_id": {"type": "string", "description": "Flathub application ID from find_app, e.g. org.gimp.GIMP"},
                    "name": {"type": "string", "description": "The app's display name, e.g. GIMP"},
                },
                "required": ["app_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_web_app",
            "description": (
                "Add a website to the app launcher as its own app, for services with no Linux app "
                "(for example Claude at https://claude.ai, ChatGPT, Notion). The user is asked to confirm first."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Name shown in the launcher, e.g. Claude"},
                    "url": {"type": "string", "description": "The https address, e.g. https://claude.ai"},
                },
                "required": ["name", "url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_app",
            "description": "Open an installed app by its Flatpak app ID.",
            "parameters": {
                "type": "object",
                "properties": {"app_id": {"type": "string", "description": "e.g. org.gimp.GIMP"}},
                "required": ["app_id"],
            },
        },
    },
]

NEEDS_CONFIRM = {"install_app", "add_web_app"}

PROMPT_ADDON = """
You can act, not just explain. Tools you have:
- find_app: search the app store. install_app: install an app (the user confirms with a button).
- add_web_app: add a website as a launcher app when there is no Linux app (the user confirms).
- open_app: open an installed app.
When the user asks you to download, get or install an app, do it: call find_app, pick the official
app from the results, then call install_app. Never say you are unable to install software.
If the app has no Linux version (Claude, ChatGPT, Microsoft Teams web, etc.), offer add_web_app
with its official website instead. After an action, say in one short sentence what happened.
"""


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "webapp"


def _flatpak(args, timeout=120):
    return subprocess.run(["flatpak", *args], capture_output=True, text=True, timeout=timeout)


def ensure_flathub():
    """Make sure a Flathub remote exists for this user (no admin password needed)."""
    out = _flatpak(["remotes", "--columns=name"], timeout=30)
    if "flathub" in out.stdout.split():
        return
    _flatpak(["remote-add", "--user", "--if-not-exists", "flathub", FLATHUB_REPO], timeout=60)


def find_app(query):
    if shutil.which("flatpak") is None:
        return "Flatpak is not available on this system."
    query = (query or "").strip()
    if not query:
        return "No search words were given."
    ensure_flathub()
    out = _flatpak(["search", "--columns=name,application,description", query], timeout=60)
    rows = []
    for line in out.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) >= 2 and APP_ID_RE.match(parts[1].strip()):
            name, app_id = parts[0].strip(), parts[1].strip()
            desc = parts[2].strip() if len(parts) > 2 else ""
            if app_id not in {r[1] for r in rows}:
                rows.append((name, app_id, desc))
    if not rows:
        return f"No apps found on Flathub for '{query}'."
    lines = [f"- {name} (app ID: {app_id}): {desc}" for name, app_id, desc in rows[:8]]
    return f"Flathub results for '{query}':\n" + "\n".join(lines)


def describe(name, args):
    """A one-line, plain-English description of an action, for the confirm button."""
    if name == "install_app":
        label = args.get("name") or args.get("app_id", "?")
        return f"Install {label} from Flathub ({args.get('app_id', '?')})"
    if name == "add_web_app":
        return f"Add {args.get('name', 'web app')} to your apps (opens {args.get('url', '?')})"
    if name == "find_app":
        return f"Search the app store for “{args.get('query', '')}”"
    if name == "open_app":
        return f"Open {args.get('app_id', '?')}"
    return name


def install_app(app_id, progress=None):
    app_id = (app_id or "").strip()
    if not APP_ID_RE.match(app_id):
        return f"'{app_id}' is not a valid app ID. Use find_app to get the exact ID."
    ensure_flathub()
    if _flatpak(["info", app_id], timeout=30).returncode == 0:
        return f"{app_id} is already installed."
    proc = subprocess.Popen(
        ["flatpak", "install", "--user", "-y", "--noninteractive", "flathub", app_id],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    tail = []
    for line in proc.stdout:
        line = line.strip()
        if line:
            tail = (tail + [line])[-5:]
            if progress:
                progress(line)
    proc.wait()
    if proc.returncode == 0:
        return f"Installed {app_id}. It is now in the app launcher."
    return f"Installing {app_id} failed: " + " / ".join(tail)


def add_web_app(name, url):
    name = (name or "").strip() or "Web app"
    parsed = urlparse((url or "").strip())
    if parsed.scheme != "https" or not parsed.netloc:
        return "Web apps need a full https:// address."
    os.makedirs(APPS_DIR, exist_ok=True)
    path = os.path.join(APPS_DIR, f"cr8-webapp-{slug(name)}.desktop")
    browser = f"firefox --new-window {parsed.geturl()}" if shutil.which("firefox") else f"xdg-open {parsed.geturl()}"
    clean = name.replace("\n", " ")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(
            "[Desktop Entry]\nType=Application\n"
            f"Name={clean}\nComment={clean} (web app added by Dennis)\n"
            f"Exec={browser}\nIcon=internet-web-browser\nCategories=Network;\nTerminal=false\n"
        )
    os.chmod(path, 0o755)
    if shutil.which("update-desktop-database"):
        subprocess.run(["update-desktop-database", APPS_DIR], capture_output=True)
    return f"Added {clean} to the app launcher. It opens {parsed.geturl()}."


def open_app(app_id):
    app_id = (app_id or "").strip()
    if not APP_ID_RE.match(app_id):
        return f"'{app_id}' is not a valid app ID."
    if _flatpak(["info", app_id], timeout=30).returncode != 0:
        return f"{app_id} is not installed."
    subprocess.Popen(["flatpak", "run", app_id], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return f"Opened {app_id}."


def execute(name, args, progress=None):
    """Run one action and return a short result text for the model and the user."""
    args = args or {}
    try:
        if name == "find_app":
            return find_app(args.get("query", ""))
        if name == "install_app":
            return install_app(args.get("app_id", ""), progress)
        if name == "add_web_app":
            return add_web_app(args.get("name", ""), args.get("url", ""))
        if name == "open_app":
            return open_app(args.get("app_id", ""))
    except (OSError, subprocess.SubprocessError) as exc:
        return f"{name} failed: {exc}"
    return f"Unknown action {name}."
