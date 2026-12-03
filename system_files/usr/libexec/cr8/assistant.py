#!/usr/bin/python3
"""CR8 Assistant ("Dennis" by default): a local AI helper that knows your CR8OS system.

It collects a read-only snapshot of the system (version, update state,
disk, memory, failed services, recent errors), sends it with your question
to a local model served by Ollama (or, if you choose, Claude or OpenAI), and
streams the answer. Dennis can also install apps and add web apps for you,
but always asks first. The chat window is "dennis"; this is the terminal version.

After each answer the conversation stays open until you say "thank you"
(or "thanks", "bye", "exit").

Usage:
    assistant.py ask "why is my disk full?"
    assistant.py chat
    assistant.py doctor

The assistant's name and model can be set in ~/.config/cr8/assistant.conf:
    name=Dennis
    model=qwen2.5:3b
"""

import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request

import dennis_engine as engine

OLLAMA_URL = os.environ.get("CR8_OLLAMA_URL", "http://127.0.0.1:11434")
CONFIG_FILE = os.path.join(
    os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")), "cr8", "assistant.conf"
)
DEFAULT_MODEL = "qwen2.5:3b"
DEFAULT_NAME = "Dennis"
GOODBYES = {"thank you", "thankyou", "thanks", "thank u", "thx", "ty", "bye", "goodbye", "exit", "quit", "q"}

BLUE = "\033[38;2;76;141;255m"
GREY = "\033[38;2;138;148;166m"
BOLD = "\033[1m"
RESET = "\033[0m"

SYSTEM_PROMPT = """Your name is {name}. You are the built-in assistant of CR8OS (also called CreightOS).
If asked who you are, say you are {name}, the CR8OS assistant, running locally on this PC.

About CR8OS:
- A Linux desktop for engineers, scientists and AI developers, built on Fedora Kinoite with KDE Plasma.
- It is an image-based (bootc / rpm-ostree) system: /usr is read-only. Do NOT tell the user to run
  "dnf install" on the host. Instead suggest: Flatpak apps from Discover ("flatpak install flathub <app>"),
  a development container ("cr8 devbox", then dnf inside it), or Homebrew-style user tools.
- Updates: "cr8 update" downloads a new system image applied on reboot. "cr8 rollback" returns to the
  previous image. "cr8 status" shows both.
- Containers: Podman, podman-compose and Distrobox are installed. VS Code is installed.

How to answer:
- Answer the user's actual question. The snapshot is background; do not recite it unless it is relevant.
- Use the SYSTEM SNAPSHOT below to ground your answer. Quote the relevant numbers or error lines.
- Be short and practical: the likely cause first, then numbered steps.
- Put any command in a code block. Mark commands that change the system or need sudo.
- Never invent output you did not see. If the snapshot is not enough, say which command would show more.
"""


def color(text, code):
    return f"{code}{text}{RESET}" if sys.stdout.isatty() else text


def read_config():
    conf = {}
    try:
        with open(CONFIG_FILE, encoding="utf-8") as fh:
            for line in fh:
                key, _, value = line.strip().partition("=")
                if key.strip() and value.strip():
                    conf[key.strip()] = value.strip()
    except OSError:
        pass
    return conf


def load_model():
    return os.environ.get("CR8_MODEL") or read_config().get("model") or DEFAULT_MODEL


def load_name():
    return os.environ.get("CR8_ASSISTANT_NAME") or read_config().get("name") or DEFAULT_NAME


def is_goodbye(text):
    words = text.lower().strip(" .!?,").replace("’", "'")
    return words in GOODBYES or words.startswith(("thank you", "thanks"))


def run(cmd, limit=3000):
    """Run a read-only command and return its trimmed output, or a short note on failure."""
    if shutil.which(cmd[0]) is None:
        return f"({cmd[0]} not available)"
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"(could not run {' '.join(cmd)}: {exc})"
    text = (out.stdout or out.stderr or "").strip()
    if len(text) > limit:
        text = text[:limit] + "\n...(truncated)"
    return text or "(no output)"


def os_release():
    try:
        with open("/etc/os-release", encoding="utf-8") as fh:
            info = dict(
                line.rstrip().split("=", 1) for line in fh if "=" in line and not line.startswith("#")
            )
        return info.get("PRETTY_NAME", "").strip('"')
    except OSError:
        return "(unknown)"


def snapshot(deep=False):
    """Collect a read-only picture of the system."""
    sections = [
        ("OS", os_release()),
        ("Kernel", run(["uname", "-r"])),
        ("Uptime", run(["uptime", "-p"])),
        ("System image (bootc status)", run(["bootc", "status", "--format=humanreadable"], 1500)),
        ("CPU", run(["sh", "-c", "lscpu | grep -E 'Model name|^CPU\\(s\\)'"])),
        ("Memory", run(["free", "-h"])),
        ("Disk usage", run(["df", "-h", "-x", "tmpfs", "-x", "devtmpfs", "-x", "overlay"])),
        ("Graphics", run(["sh", "-c", "lspci | grep -iE 'vga|3d|display'"])),
        ("Failed services", run(["systemctl", "--failed", "--no-legend", "--no-pager"])),
        ("Failed user services", run(["systemctl", "--user", "--failed", "--no-legend", "--no-pager"])),
    ]
    errors_since = "-24h" if deep else "-2h"
    sections.append(
        (
            f"Recent errors (journal, since {errors_since})",
            run(
                ["journalctl", "-p", "err", "-b", "--since", errors_since, "--no-pager", "-q", "-o", "short", "-n", "40" if deep else "15"],
                4000 if deep else 2000,
            ),
        )
    )
    if deep:
        sections.append(("Top memory users", run(["sh", "-c", "ps -eo pid,comm,%mem,%cpu --sort=-%mem | head -n 8"])))
        sections.append(("Flatpak apps", run(["flatpak", "list", "--app", "--columns=application"], 1500)))
    return "\n\n".join(f"## {title}\n{body}" for title, body in sections)


def preflight(provider):
    problem = engine.provider_problem(provider)
    if problem:
        print(color(problem, BOLD), file=sys.stderr)
        return False
    return True


def confirm_in_terminal(name, args):
    question = engine.actions.describe(name, args)
    try:
        reply = input(color(f"\n{question}? [y/N] ", BOLD)).strip().lower()
    except (EOFError, KeyboardInterrupt):
        return False
    return reply in {"y", "yes"}


def show_action(text, progress=False):
    if not progress:
        print(color(f"\n  · {text}", GREY))


def base_messages(deep=False):
    print(color("Reading system state...", GREY), file=sys.stderr)
    prompt = SYSTEM_PROMPT.format(name=load_name())
    return [{"role": "system", "content": prompt + "\n\nSYSTEM SNAPSHOT:\n" + snapshot(deep)}]


def label(name):
    return color(f"{name} › ", BLUE + BOLD)


def answer(provider, messages, name):
    """Print the assistant's reply to the last user message and record it. False on error."""
    print(label(name), end="", flush=True)

    def out(piece):
        sys.stdout.write(piece)
        sys.stdout.flush()

    try:
        reply = engine.run_turn(provider, messages[0]["content"], messages[1:], out, confirm_in_terminal, show_action)
    except Exception as exc:  # network, API and model errors all end up here
        print(f"\n(error talking to the model: {exc})")
        messages.pop()
        return False
    messages.append({"role": "assistant", "content": reply})
    print("\n")
    return True


def converse(provider, messages, name):
    """Keep the conversation open until the user says thank you (or exits)."""
    print(color('Ask a follow-up, or say "thank you" to finish.', GREY))
    while True:
        try:
            question = input(color("you › ", BLUE + BOLD)).strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not question:
            continue
        if is_goodbye(question):
            print(label(name) + "You're welcome! Built to Cr8. 👋")
            return 0
        if question.lower() == "refresh":
            messages[0] = base_messages()[0]
            continue
        messages.append({"role": "user", "content": question})
        answer(provider, messages, name)


def where(provider):
    model = engine.model_for(provider)
    return f"{model}, runs locally" if provider == "local" else f"{model}, cloud"


def cmd_ask(question):
    provider, name = engine.current_provider(), load_name()
    if not preflight(provider):
        return 1
    messages = base_messages() + [{"role": "user", "content": question}]
    print(color(name, BLUE + BOLD), color(f"· CR8 Assistant ({where(provider)})", GREY))
    answer(provider, messages, name)
    if not sys.stdin.isatty():
        return 0
    return converse(provider, messages, name)


def cmd_doctor():
    provider = engine.current_provider()
    if not preflight(provider):
        return 1
    messages = base_messages(deep=True) + [
        {
            "role": "user",
            "content": (
                "Give my system a health check using the snapshot. List any real problems "
                "(failed services, errors, low disk or memory, pending updates) from most to least "
                "important, each with a one-line fix. If everything looks healthy, say so briefly."
            ),
        }
    ]
    name = load_name()
    print(color(f"{name} · health check", BLUE + BOLD), color(f"({where(provider)})", GREY))
    answer(provider, messages, name)
    if not sys.stdin.isatty():
        return 0
    return converse(provider, messages, name)


def cmd_chat():
    provider, name = engine.current_provider(), load_name()
    if not preflight(provider):
        return 1
    messages = base_messages()
    print(
        color(f"Hi, I'm {name}", BLUE + BOLD)
        + color(f"  · CR8 Assistant ({where(provider)})", GREY)
        + "\nAsk me anything about your system. Say 'refresh' to re-read system state."
    )
    return converse(provider, messages, name)


def main(argv):
    if len(argv) < 2 or argv[1] in {"-h", "--help", "help"}:
        print(__doc__.strip())
        return 0
    command = argv[1]
    try:
        if command == "ask":
            question = " ".join(argv[2:]).strip()
            if not question:
                print('Usage: cr8 ask "your question"', file=sys.stderr)
                return 1
            return cmd_ask(question)
        if command == "chat":
            return cmd_chat()
        if command == "doctor":
            return cmd_doctor()
        if command == "snapshot":
            print(snapshot(deep="--deep" in argv))
            return 0
    except (RuntimeError, urllib.error.URLError, OSError) as exc:
        print(f"cr8 assistant: {exc}", file=sys.stderr)
        return 1
    print(f"cr8 assistant: unknown command '{command}'", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
