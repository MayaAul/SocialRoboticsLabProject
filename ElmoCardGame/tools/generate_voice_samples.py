#!/usr/bin/env python3
"""Render the same three sentences in several candidate voices into voice_samples/ so the team can
listen and choose. All offline (Piper TTS) after the one-time model download; pitch/robot variants
via ffmpeg. Then render the chosen voice with tools/generate_voice.py.

  python tools/generate_voice_samples.py [--model-dir DIR]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import voice_lib as vl  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SENTENCES = [
    "Hello! Play this game with me!",
    "I was thinking about card number two! What do you think?",
    "Oh no, I'm so sorry! Next time I will do better. I know what my mistake was!",
]

# (file name, voice, speaker, pitch semitones, effect, description)
CANDIDATES = [
    ("01_amy.wav", "amy", None, 0, None, "US female, warm (median F0 ~218 Hz)"),
    ("01_amy_pitch+3.wav", "amy", None, 3, None, "amy, 3 semitones higher"),
    ("02_lessac.wav", "lessac", None, 0, None, "US female, clear studio voice (~209 Hz)"),
    ("02_lessac_pitch+3.wav", "lessac", None, 3, None, "lessac, 3 semitones higher (PROVISIONAL DEFAULT)"),
    ("02_lessac_pitch+5.wav", "lessac", None, 5, None, "lessac, 5 semitones higher (very cute / cartoonish)"),
    ("03_alba.wav", "alba", None, 0, None, "Scottish-English female (~204 Hz)"),
    ("03_alba_pitch+3.wav", "alba", None, 3, None, "alba, 3 semitones higher"),
    ("04_jenny.wav", "jenny", None, 0, None, "British female, expressive (~208 Hz)"),
    ("04_jenny_pitch+3.wav", "jenny", None, 3, None, "jenny, 3 semitones higher"),
    ("05_hfc_female.wav", "hfc_female", None, 0, None, "US female, already high (~252 Hz)"),
    ("05_hfc_female_pitch+2.wav", "hfc_female", None, 2, None, "hfc_female, 2 semitones higher"),
    ("06_libritts54.wav", "libritts_r", 54, 0, None, "LibriTTS-R speaker 54, high voice (~276 Hz)"),
    ("06_libritts24_pitch+3.wav", "libritts_r", 24, 3, None,
     "LibriTTS-R speaker 24 (~166 Hz) + 3 semitones -> fairly gender-neutral"),
    ("07_lessac_robot.wav", "lessac", None, 0, "robot", "lessac with monotone robot effect"),
    ("07_lessac_pitch+3_robot.wav", "lessac", None, 3, "robot", "lessac +3 semitones with robot effect"),
]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--model-dir", default=str(vl.DEFAULT_MODEL_DIR))
    ap.add_argument("--out-dir", default=str(ROOT / "voice_samples"))
    ap.add_argument("--ffmpeg", default=None)
    a = ap.parse_args()
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for name, voice, spk, pitch, effect, desc in CANDIDATES:
        onnx = vl.model_path(voice, Path(a.model_dir))
        chunks = [vl.synthesize(t, onnx, spk) for t in SENTENCES]
        vl.postprocess(vl.concat_wavs(chunks, 0.7), out / name, pitch, effect, a.ffmpeg)
        cmd = f"--voice {voice}" + (f" --speaker {spk}" if spk is not None else "") + \
              (f" --pitch {pitch}" if pitch else "") + (f" --effect {effect}" if effect else "")
        rows.append((name, desc, cmd, vl.wav_duration(out / name)))
        print(f"  {name:<30} {desc}")
    with open(out / "README.md", "w", encoding="utf-8") as f:
        f.write("# Voice samples (listen and choose)\n\n")
        f.write("Every file contains the same three sentences:\n\n")
        for s in SENTENCES:
            f.write(f"1. \"{s}\"\n")
        f.write("\nAll voices are free and run **offline**: [Piper TTS](https://github.com/rhasspy/piper) "
                "(MIT) with voices from [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices) "
                "(see each voice's MODEL_CARD there for its license/dataset). Pitch variants use ffmpeg "
                "`rubberband` (tempo unchanged); `robot` = ffmpeg FFT robotisation filter.\n\n")
        f.write("| File | Description | Render all utterances with |\n|---|---|---|\n")
        for name, desc, cmd, dur in rows:
            f.write(f"| `{name}` | {desc} ({dur:.1f} s) | `python tools/generate_voice.py {cmd}` |\n")
        f.write("\nAfter choosing: run the command in the last column, then `python tools/upload_assets.py` "
                "and play a test round. The current assets/sounds set is PROVISIONAL (lessac +3).\n")
    print(f"wrote {len(rows)} samples + README.md to {out}")


if __name__ == "__main__":
    main()
