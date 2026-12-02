"""Shared helpers for offline TTS with Piper (https://github.com/rhasspy/piper, MIT; voices from
https://huggingface.co/rhasspy/piper-voices) and post-processing with ffmpeg.

Only needed for asset generation (requirements-tools.txt), not for running the game.
"""
from __future__ import annotations

import io
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import wave
from pathlib import Path
from typing import Optional, Sequence

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MODEL_DIR = ROOT / "tools" / "piper_models"
HF_BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/main/"

# short name -> path inside the rhasspy/piper-voices repository (without extension)
VOICES = {
    "amy": "en/en_US/amy/medium/en_US-amy-medium",
    "lessac": "en/en_US/lessac/medium/en_US-lessac-medium",
    "alba": "en/en_GB/alba/medium/en_GB-alba-medium",
    "jenny": "en/en_GB/jenny_dioco/medium/en_GB-jenny_dioco-medium",
    "hfc_female": "en/en_US/hfc_female/medium/en_US-hfc_female-medium",
    "libritts_r": "en/en_US/libritts_r/medium/en_US-libritts_r-medium",
}

OUT_RATE = 44100  # robot plays WAV with pw-play; 44.1 kHz mono 16-bit is a safe format


def model_path(voice: str, model_dir: Path = DEFAULT_MODEL_DIR, download: bool = True) -> Path:
    """Return the local .onnx path of a voice, downloading it (once) if needed."""
    if voice not in VOICES:
        p = Path(voice)
        if p.suffix == ".onnx" and p.exists():
            return p
        raise SystemExit(f"unknown voice '{voice}'. Known: {', '.join(VOICES)} (or a path to an .onnx file)")
    rel = VOICES[voice]
    model_dir = Path(model_dir)
    model_dir.mkdir(parents=True, exist_ok=True)
    onnx = model_dir / (Path(rel).name + ".onnx")
    cfg = model_dir / (Path(rel).name + ".onnx.json")
    for local, ext in ((onnx, ".onnx"), (cfg, ".onnx.json")):
        if local.exists() and local.stat().st_size > 0:
            continue
        if not download:
            raise SystemExit(f"model missing: {local}")
        url = HF_BASE + rel + ext + "?download=true"
        print(f"  downloading {url}", flush=True)
        tmp = local.with_suffix(local.suffix + ".part")
        urllib.request.urlretrieve(url, tmp)
        tmp.replace(local)
    return onnx


_VOICE_CACHE = {}


def synthesize(text: str, onnx: Path, speaker: Optional[int] = None,
               length_scale: Optional[float] = None) -> bytes:
    """Synthesize text with Piper; returns raw WAV bytes (mono, model sample rate)."""
    try:
        from piper import PiperVoice, SynthesisConfig  # piper-tts >= 1.3
    except ImportError:
        sys.exit("piper-tts is not installed: pip install -r requirements-tools.txt")
    key = str(onnx)
    if key not in _VOICE_CACHE:
        _VOICE_CACHE[key] = PiperVoice.load(str(onnx))
    voice = _VOICE_CACHE[key]
    syn = SynthesisConfig(speaker_id=speaker, length_scale=length_scale)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        voice.synthesize_wav(text, wf, syn_config=syn)
    return buf.getvalue()


def concat_wavs(chunks: Sequence[bytes], gap_s: float = 0.6) -> bytes:
    params = None
    frames = []
    for c in chunks:
        with wave.open(io.BytesIO(c), "rb") as r:
            if params is None:
                params = r.getparams()
            frames.append(r.readframes(r.getnframes()))
    assert params is not None
    silence = b"\x00" * int(params.framerate * gap_s) * params.sampwidth * params.nchannels
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setparams(params)
        w.writeframes(silence.join(frames))
    return out.getvalue()


def find_ffmpeg(explicit: Optional[str] = None) -> Optional[str]:
    if explicit:
        return explicit
    return shutil.which("ffmpeg")


def _has_rubberband(ffmpeg: str) -> bool:
    try:
        out = subprocess.run([ffmpeg, "-hide_banner", "-filters"], capture_output=True, text=True).stdout
        return " rubberband " in out
    except OSError:
        return False


ROBOT_FILTER = ("afftfilt=real='hypot(re,im)*sin(0)':imag='hypot(re,im)*cos(0)':"
                "win_size=512:overlap=0.75")


def postprocess(wav_bytes: bytes, out_path: Path, pitch_semitones: float = 0.0,
                effect: Optional[str] = None, ffmpeg: Optional[str] = None) -> None:
    """Pitch-shift (tempo preserved) / robot effect / resample to 44.1 kHz and write out_path."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    ff = find_ffmpeg(ffmpeg)
    filters = []
    with wave.open(io.BytesIO(wav_bytes), "rb") as r:
        sr = r.getframerate()
    if pitch_semitones:
        if not ff:
            sys.exit("ffmpeg is needed for --pitch (Windows: winget install Gyan.FFmpeg; macOS: brew install ffmpeg)")
        ratio = 2 ** (pitch_semitones / 12.0)
        if _has_rubberband(ff):
            filters.append(f"rubberband=pitch={ratio:.5f}")
        else:  # resample trick: higher pitch, then restore tempo
            filters.append(f"asetrate={int(sr * ratio)},aresample={sr},atempo={1 / ratio:.5f}")
    if effect == "robot":
        if not ff:
            sys.exit("ffmpeg is needed for --effect robot")
        filters.append(ROBOT_FILTER)
    elif effect:
        sys.exit(f"unknown effect {effect}")
    if not ff:  # no processing possible/needed: write as is
        out_path.write_bytes(wav_bytes)
        return
    filters.append(f"aresample={OUT_RATE}")
    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / "in.wav"
        src.write_bytes(wav_bytes)
        cmd = [ff, "-hide_banner", "-loglevel", "error", "-y", "-i", str(src),
               "-af", ",".join(filters), "-ac", "1", "-c:a", "pcm_s16le", str(out_path)]
        subprocess.run(cmd, check=True)


def wav_duration(path: Path) -> float:
    with wave.open(str(path), "rb") as r:
        return r.getnframes() / float(r.getframerate())
