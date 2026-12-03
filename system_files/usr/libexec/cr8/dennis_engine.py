"""The thinking part of Dennis: talks to a model and runs the action loop.

Three providers share one interface:
  local      Ollama on this PC (default, private, works offline)
  anthropic  Claude through the Anthropic API (needs an API key)
  openai     OpenAI models through the OpenAI API (needs an API key)

A conversation is kept as a list of {"role": "user"|"assistant", "content": str}.
``run_turn`` answers the last user message, streaming text through ``on_text``,
asking ``confirm(name, args)`` before any action that changes the system, and
returns the final reply text.
"""

import glob
import json
import os
import site
import sys
import threading
import urllib.error
import urllib.request

import dennis_actions as actions

CONFIG_HOME = os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config"))
DATA_HOME = os.environ.get("XDG_DATA_HOME", os.path.expanduser("~/.local/share"))
CONFIG_FILE = os.path.join(CONFIG_HOME, "cr8", "assistant.conf")
KEYS_FILE = os.path.join(CONFIG_HOME, "cr8", "cloud-keys.json")
CLOUD_VENV = os.path.join(DATA_HOME, "cr8", "cloud-venv")
OLLAMA_URL = os.environ.get("CR8_OLLAMA_URL", "http://127.0.0.1:11434")

DEFAULT_LOCAL_MODEL = "qwen2.5:3b"
ANTHROPIC_MODELS = ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"]
# Models that accept server-side refusal fallbacks ("default" routing)
ANTHROPIC_FALLBACK_MODELS = {"claude-opus-5-5", "claude-sonnet-5-5"}
OPENAI_DEFAULT_MODEL = "gpt-5"
PROVIDERS = {"local": "Local (this PC)", "anthropic": "Claude (Anthropic)", "openai": "OpenAI"}
MAX_ACTION_ROUNDS = 6


class Stopped(Exception):
    """Raised when the user presses Stop."""


# ---------------------------------------------------------------- settings

def read_config():
    conf = {}
    try:
        with open(CONFIG_FILE, encoding="utf-8") as fh:
            for line in fh:
                key, _, value = line.strip().partition("=")
                if key.strip() and value.strip() and not key.startswith("#"):
                    conf[key.strip()] = value.strip()
    except OSError:
        pass
    return conf


def write_config(updates):
    conf = read_config()
    conf.update({k: v for k, v in updates.items() if v is not None})
    os.makedirs(os.path.dirname(CONFIG_FILE), exist_ok=True)
    with open(CONFIG_FILE, "w", encoding="utf-8") as fh:
        for key, value in conf.items():
            fh.write(f"{key}={value}\n")


def read_keys():
    try:
        with open(KEYS_FILE, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_key(provider, key):
    keys = read_keys()
    if key:
        keys[provider] = key.strip()
    else:
        keys.pop(provider, None)
    os.makedirs(os.path.dirname(KEYS_FILE), exist_ok=True)
    fd = os.open(KEYS_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(keys, fh)
    os.chmod(KEYS_FILE, 0o600)


def current_provider():
    p = os.environ.get("CR8_PROVIDER") or read_config().get("provider", "local")
    return p if p in PROVIDERS else "local"


def model_for(provider):
    conf = read_config()
    if provider == "anthropic":
        return conf.get("anthropic_model", ANTHROPIC_MODELS[0])
    if provider == "openai":
        return conf.get("openai_model", OPENAI_DEFAULT_MODEL)
    return os.environ.get("CR8_MODEL") or conf.get("model", DEFAULT_LOCAL_MODEL)


def use_cloud_libraries():
    """Make the Anthropic/OpenAI SDKs from `cr8 ai cloud` importable."""
    for path in glob.glob(os.path.join(CLOUD_VENV, "lib", "python3*", "site-packages")):
        if path not in sys.path:
            site.addsitedir(path)


def provider_problem(provider):
    """Return None if the provider is ready, otherwise a short explanation."""
    if provider == "local":
        tags = ollama_models()
        if tags is None:
            return "The local AI engine isn't running yet. Set it up once with: cr8 ai setup"
        model = model_for("local")
        if not any(m == model or m.split(":")[0] == model for m in tags):
            return f"The model {model} isn't downloaded yet. Run: cr8 ai setup"
        return None
    use_cloud_libraries()
    module = "anthropic" if provider == "anthropic" else "openai"
    try:
        __import__(module)
    except ImportError:
        return "Cloud support isn't installed yet. Run once: cr8 ai cloud"
    if provider == "openai" and not (read_keys().get("openai") or os.environ.get("OPENAI_API_KEY")):
        return "Add your OpenAI API key in Dennis → Settings."
    if provider == "anthropic" and not (read_keys().get("anthropic") or os.environ.get("ANTHROPIC_API_KEY")):
        return "Add your Anthropic API key in Dennis → Settings."
    return None


# ---------------------------------------------------------------- helpers

def ollama_models():
    try:
        with urllib.request.urlopen(f"{OLLAMA_URL}/api/tags", timeout=3) as resp:
            tags = json.load(resp)
        return [m.get("name", "") for m in tags.get("models", [])]
    except (urllib.error.URLError, OSError, ValueError):
        return None


def _valid_args(name, args):
    """Check a tool call's arguments against its schema (types and required keys)."""
    if not isinstance(args, dict):
        return False
    spec = next((t["function"] for t in actions.TOOLS if t["function"]["name"] == name), None)
    if spec is None:
        return False
    params = spec["parameters"]
    if any(not isinstance(args.get(k), str) or not args.get(k).strip() for k in params.get("required", [])):
        return False
    return all(isinstance(args[k], str) for k in args if k in params["properties"])


def _run_action(name, args, confirm, on_action):
    """Validate, confirm when needed, execute. Returns (result_text, is_error)."""
    if not _valid_args(name, args):
        return f"Invalid arguments for {name}: {json.dumps(args)}", True
    label = actions.describe(name, args)
    if name in actions.NEEDS_CONFIRM and not confirm(name, args):
        on_action(f"Cancelled: {label}")
        return "The user declined this action. Do not retry it unless they ask again.", False
    on_action(f"{label}…")
    result = actions.execute(name, args, progress=lambda line: on_action(line, progress=True))
    on_action(result)
    return result, False


# ---------------------------------------------------------------- providers

def _turn_local(model, system, history, on_text, confirm, on_action, stop):
    messages = [{"role": "system", "content": system}] + list(history)
    tools = actions.TOOLS
    for _ in range(MAX_ACTION_ROUNDS):
        body = {"model": model, "messages": messages, "stream": True}
        if tools:
            body["tools"] = tools
        req = urllib.request.Request(
            f"{OLLAMA_URL}/api/chat", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}
        )
        text, calls = [], []
        try:
            with urllib.request.urlopen(req, timeout=600) as resp:
                for raw in resp:
                    if stop.is_set():
                        raise Stopped()
                    if not raw.strip():
                        continue
                    chunk = json.loads(raw)
                    if "error" in chunk:
                        raise RuntimeError(chunk["error"])
                    msg = chunk.get("message", {})
                    if msg.get("content"):
                        text.append(msg["content"])
                        on_text(msg["content"])
                    calls.extend(msg.get("tool_calls") or [])
                    if chunk.get("done"):
                        break
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")
            if tools and "does not support tools" in detail:
                tools = None  # older model: answer without actions
                continue
            raise RuntimeError(f"Ollama returned {exc.code}: {detail}") from exc
        reply = "".join(text)
        if not calls:
            return reply
        messages.append({"role": "assistant", "content": reply, "tool_calls": calls})
        for call in calls:
            fn = call.get("function", {})
            args = fn.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except ValueError:
                    args = None
            result, _ = _run_action(fn.get("name", ""), args, confirm, on_action)
            messages.append({"role": "tool", "content": result, "tool_name": fn.get("name", "")})
        if reply:
            on_text("\n\n")
    return "".join(text)


def _turn_anthropic(model, system, history, on_text, confirm, on_action, stop):
    use_cloud_libraries()
    import anthropic

    key = read_keys().get("anthropic")
    client = anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()
    tools = [
        {
            "name": t["function"]["name"],
            "description": t["function"]["description"],
            "input_schema": t["function"]["parameters"],
            "eager_input_streaming": True,
        }
        for t in actions.TOOLS
    ]
    extra = {}
    if model in ANTHROPIC_FALLBACK_MODELS:
        extra = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
    messages = [dict(m) for m in history]
    shown = []
    for _ in range(MAX_ACTION_ROUNDS):
        try:
            with client.beta.messages.stream(
                model=model,
                max_tokens=16000,
                system=system,
                messages=messages,
                tools=tools,
                output_config={"effort": "medium"},
                **extra,
            ) as stream:
                for event in stream:
                    if stop.is_set():
                        raise Stopped()
                    if event.type == "text":
                        shown.append(event.text)
                        on_text(event.text)
                response = stream.get_final_message()
        except ValueError:
            # Tool input JSON the SDK could not parse: ask again (bounded by the loop).
            continue
        if response.stop_reason == "refusal":
            note = "\n\n(Claude declined this request.)"
            on_text(note)
            return "".join(shown) + note
        tool_uses = [b for b in response.content if b.type == "tool_use"]
        if not tool_uses:
            return "".join(shown)
        if response.stop_reason == "max_tokens":
            return "".join(shown) + "\n\n(The answer was cut off.)"
        messages.append({"role": "assistant", "content": response.content})
        results = []
        for block in tool_uses:
            result, is_error = _run_action(block.name, block.input, confirm, on_action)
            results.append({"type": "tool_result", "tool_use_id": block.id, "content": result, "is_error": is_error})
        messages.append({"role": "user", "content": results})
        if shown:
            on_text("\n\n")
            shown.append("\n\n")
    return "".join(shown)


def _turn_openai(model, system, history, on_text, confirm, on_action, stop):
    use_cloud_libraries()
    from openai import OpenAI

    key = read_keys().get("openai")
    client = OpenAI(api_key=key) if key else OpenAI()
    messages = [{"role": "system", "content": system}] + [dict(m) for m in history]
    shown = []
    for _ in range(MAX_ACTION_ROUNDS):
        stream = client.chat.completions.create(model=model, messages=messages, tools=actions.TOOLS, stream=True)
        text, calls = [], {}
        try:
            for chunk in stream:
                if stop.is_set():
                    raise Stopped()
                if not chunk.choices:
                    continue
                delta = chunk.choices[0].delta
                if delta.content:
                    text.append(delta.content)
                    shown.append(delta.content)
                    on_text(delta.content)
                for tc in delta.tool_calls or []:
                    slot = calls.setdefault(tc.index, {"id": "", "name": "", "arguments": ""})
                    slot["id"] = tc.id or slot["id"]
                    if tc.function:
                        slot["name"] += tc.function.name or ""
                        slot["arguments"] += tc.function.arguments or ""
        finally:
            stream.close()
        if not calls:
            return "".join(shown)
        ordered = [calls[i] for i in sorted(calls)]
        messages.append(
            {
                "role": "assistant",
                "content": "".join(text) or None,
                "tool_calls": [
                    {"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": c["arguments"]}}
                    for c in ordered
                ],
            }
        )
        for c in ordered:
            try:
                args = json.loads(c["arguments"] or "{}")
            except ValueError:
                args = None
            result, _ = _run_action(c["name"], args, confirm, on_action)
            messages.append({"role": "tool", "tool_call_id": c["id"], "content": result})
        if shown:
            on_text("\n\n")
            shown.append("\n\n")
    return "".join(shown)


TURNS = {"local": _turn_local, "anthropic": _turn_anthropic, "openai": _turn_openai}


def run_turn(provider, system, history, on_text, confirm, on_action=lambda *a, **k: None, stop=None):
    """Answer the last user message in ``history``. Returns the full reply text."""
    stop = stop or threading.Event()
    return TURNS[provider](model_for(provider), system + "\n" + actions.PROMPT_ADDON, history, on_text, confirm, on_action, stop)
