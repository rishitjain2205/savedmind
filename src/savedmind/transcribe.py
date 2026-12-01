"""Speech to text, on your own computer, with the open Whisper model.

Claude cannot listen to audio, so this is the one step that is not Claude. It runs offline
and free; nothing leaves your machine. Turn it off with whisper_model = "".

Engines: mlx-whisper on Apple Silicon Macs (uses the Mac's GPU), faster-whisper everywhere
else. Reels are often music, where Whisper loops on invented words and gets very slow, so:
  1. a voice detector (Silero VAD, bundled with faster-whisper) finds the spoken parts first,
     and Whisper is skipped when nobody talks;
  2. Whisper decodes once (temperature 0, no retry ladder);
  3. lines that repeat themselves (the classic hallucination) are dropped.
"""

from __future__ import annotations

import platform
import subprocess
import zlib
from dataclasses import dataclass
from pathlib import Path

SR = 16000
_cache: dict = {}

MLX_MODELS = {
    "tiny": "mlx-community/whisper-tiny-mlx",
    "base": "mlx-community/whisper-base-mlx",
    "small": "mlx-community/whisper-small-mlx",
    "medium": "mlx-community/whisper-medium-mlx",
    "large-v3": "mlx-community/whisper-large-v3-mlx",
    "turbo": "mlx-community/whisper-large-v3-turbo",
}


@dataclass
class Transcript:
    text: str
    language: str = ""
    seconds_of_speech: float = 0.0
    engine: str = ""


def _has(mod: str) -> bool:
    try:
        __import__(mod)
        return True
    except ImportError:
        return False


def engine() -> str:
    if platform.system() == "Darwin" and platform.machine() == "arm64" and _has("mlx_whisper"):
        return "mlx"
    if _has("faster_whisper"):
        return "faster-whisper"
    return ""


def available() -> bool:
    return bool(engine())


def load_audio(video: Path):
    import numpy as np

    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(video), "-vn", "-ac", "1", "-ar", str(SR),
         "-f", "f32le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32)


def speech_chunks(audio) -> list[tuple[int, int]]:
    """Sample ranges that contain a voice. Uses faster-whisper's bundled Silero VAD (CPU, fast)."""
    try:
        from faster_whisper.vad import VadOptions, get_speech_timestamps
    except ImportError:
        return [(0, len(audio))]
    ts = get_speech_timestamps(audio, VadOptions(min_silence_duration_ms=500, speech_pad_ms=200))
    return [(t["start"], t["end"]) for t in ts]


def _looks_hallucinated(text: str) -> bool:
    t = text.strip()
    if len(t) < 20:
        return False
    # Highly compressible text = the same few characters over and over ("0.0.0.0.0...").
    # Real speech in English or Hindi compresses to roughly 0.6-1.0; loops to about 0.25.
    return len(zlib.compress(t.encode())) / len(t.encode()) < 0.3


def transcribe(video: Path, model_name: str = "small") -> Transcript | None:
    eng = engine()
    if not model_name or not eng:
        return None
    import numpy as np

    audio = load_audio(video)
    if audio.size == 0:
        return Transcript("", "", 0.0, eng)
    chunks = speech_chunks(audio)
    speech_s = sum(e - s for s, e in chunks) / SR
    if speech_s < 1.0:
        return Transcript("", "", round(speech_s, 1), eng)
    voiced = np.concatenate([audio[s:e] for s, e in chunks])
    # Map positions in the voiced-only audio back to the original timeline for timestamps.
    offsets, pos = [], 0
    for s, e in chunks:
        offsets.append((pos, s))
        pos += e - s

    def real_time(t: float) -> int:
        sample = int(t * SR)
        base = max((o for o in offsets if o[0] <= sample), default=(0, 0))
        return int((base[1] + sample - base[0]) / SR)

    if eng == "mlx":
        import mlx_whisper

        r = mlx_whisper.transcribe(voiced, path_or_hf_repo=MLX_MODELS.get(model_name, model_name),
                                   temperature=0.0, condition_on_previous_text=False, verbose=None)
        segs = [(seg["start"], seg["text"]) for seg in r.get("segments", [])]
        lang = r.get("language") or ""
    else:
        from faster_whisper import WhisperModel

        model = _cache.get(model_name)
        if model is None:
            model = WhisperModel(model_name, device="cpu", compute_type="int8", cpu_threads=4)
            _cache[model_name] = model
        it, info = model.transcribe(voiced, beam_size=1, temperature=0.0,
                                    condition_on_previous_text=False)
        segs = [(seg.start, seg.text) for seg in it]
        lang = info.language or ""

    parts = [f"[{real_time(st)}s] {txt.strip()}" for st, txt in segs
             if txt.strip() and not _looks_hallucinated(txt)]
    return Transcript(" ".join(parts), lang, round(speech_s, 1), eng)
