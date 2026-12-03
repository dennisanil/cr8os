"""Offline voice for Dennis: push-to-talk speech-to-text and spoken answers.

Speech to text uses whisper.cpp (installed in CR8OS) with a model that
`cr8 ai voice` downloads once. Spoken answers use Piper (natural voice,
its standalone build is downloaded by `cr8 ai voice`) and fall back to eSpeak NG. Audio goes
through PipeWire (pw-record / pw-play). Nothing leaves the PC.
"""

import os
import re
import shutil
import signal
import subprocess
import tempfile

DATA_HOME = os.environ.get("XDG_DATA_HOME", os.path.expanduser("~/.local/share"))
VOICE_DIR = os.path.join(DATA_HOME, "cr8", "voice")
WHISPER_MODEL = os.path.join(VOICE_DIR, "ggml-base.en.bin")
PIPER_BIN = os.path.join(VOICE_DIR, "piper", "piper")
PIPER_VOICE = os.path.join(VOICE_DIR, "en_US-lessac-medium.onnx")


def whisper_binary():
    for name in ("whisper-cli", "whisper-cpp", "whisper.cpp", "whisper-cpp-cli"):
        path = shutil.which(name)
        if path:
            return path
    for folder in os.environ.get("PATH", "/usr/bin").split(os.pathsep):
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            continue
        for name in names:
            if name.startswith("whisper") and "cli" in name and os.access(os.path.join(folder, name), os.X_OK):
                return os.path.join(folder, name)
    return None


def can_listen():
    return bool(whisper_binary() and os.path.exists(WHISPER_MODEL) and shutil.which("pw-record"))


def piper_ready():
    return os.access(PIPER_BIN, os.X_OK) and os.path.exists(PIPER_VOICE)


def can_speak():
    return bool(shutil.which("pw-play") and (piper_ready() or shutil.which("espeak-ng")))


def setup_hint():
    return "Voice needs a one-time download (about 200 MB). Run: cr8 ai voice"


class Recorder:
    """Records the microphone to a 16 kHz mono WAV file until stop() is called."""

    def __init__(self):
        self.proc = None
        self.path = None

    def start(self):
        fd, self.path = tempfile.mkstemp(prefix="dennis-", suffix=".wav")
        os.close(fd)
        self.proc = subprocess.Popen(
            ["pw-record", "--rate", "16000", "--channels", "1", "--format", "s16", self.path],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def stop(self):
        """Stop recording and return the WAV path (or None)."""
        if not self.proc:
            return None
        self.proc.send_signal(signal.SIGINT)
        try:
            self.proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        self.proc = None
        return self.path


def transcribe(wav_path, language="en"):
    """Turn a recording into text with whisper.cpp. Returns '' if nothing was heard."""
    binary = whisper_binary()
    if not binary:
        raise RuntimeError("whisper.cpp is not installed")
    try:
        out = subprocess.run(
            [binary, "-m", WHISPER_MODEL, "-f", wav_path, "-l", language, "-nt", "-np"],
            capture_output=True,
            text=True,
            timeout=120,
        )
    finally:
        try:
            os.remove(wav_path)
        except OSError:
            pass
    text = " ".join(line.strip() for line in out.stdout.splitlines() if line.strip())
    # whisper marks silence and noise like [BLANK_AUDIO] or (wind blowing)
    text = re.sub(r"\[[^\]]*\]|\([^)]*\)", "", text).strip()
    return text


def speakable(markdown):
    """Strip code blocks and markdown symbols so the voice reads only the words."""
    text = re.sub(r"```.*?```", " I've put the command on screen. ", markdown, flags=re.S)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"[#*_>|]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def speak(markdown):
    """Start speaking the text. Returns the player process (call .terminate() to stop) or None."""
    text = speakable(markdown)
    if not text or not shutil.which("pw-play"):
        return None
    fd, wav = tempfile.mkstemp(prefix="dennis-say-", suffix=".wav")
    os.close(fd)
    made = False
    if piper_ready():
        res = subprocess.run(
            [PIPER_BIN, "--model", PIPER_VOICE, "--output_file", wav],
            input=text,
            text=True,
            capture_output=True,
            timeout=120,
        )
        made = res.returncode == 0
    if not made and shutil.which("espeak-ng"):
        res = subprocess.run(["espeak-ng", "-s", "165", "-w", wav, text], capture_output=True, timeout=60)
        made = res.returncode == 0
    if not made:
        return None
    return subprocess.Popen(["sh", "-c", 'pw-play "$1"; rm -f "$1"', "sh", wav])
