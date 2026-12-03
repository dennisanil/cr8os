"""Piper text-to-speech helper, run with the Python from Dennis's voice venv.

Usage: python3 dennis_tts.py <voice.onnx> <out.wav>   (text on stdin)
Works with both the 1.2 and 1.3+ Piper Python APIs.
"""

import sys
import wave


def main():
    voice_path, out_path = sys.argv[1], sys.argv[2]
    text = sys.stdin.read().strip()
    from piper import PiperVoice

    voice = PiperVoice.load(voice_path)
    with wave.open(out_path, "wb") as wav:
        if hasattr(voice, "synthesize_wav"):
            voice.synthesize_wav(text, wav)
        else:
            voice.synthesize(text, wav)
    return 0


if __name__ == "__main__":
    sys.exit(main())
