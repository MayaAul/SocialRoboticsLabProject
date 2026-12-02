# Voice samples (listen and choose)

Every file contains the same three sentences:

1. "Hello! Play this game with me!"
1. "I was thinking about card number two! What do you think?"
1. "Oh no, I'm so sorry! Next time I will do better. I know what my mistake was!"

All voices are free and run **offline**: [Piper TTS](https://github.com/rhasspy/piper) (MIT) with voices from [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices) (see each voice's MODEL_CARD there for its license/dataset). Pitch variants use ffmpeg `rubberband` (tempo unchanged); `robot` = ffmpeg FFT robotisation filter.

| File | Description | Render all utterances with |
|---|---|---|
| `01_amy.wav` | US female, warm (median F0 ~218 Hz) (15.8 s) | `python tools/generate_voice.py --voice amy` |
| `01_amy_pitch+3.wav` | amy, 3 semitones higher (15.7 s) | `python tools/generate_voice.py --voice amy --pitch 3` |
| `02_lessac.wav` | US female, clear studio voice (~209 Hz) (10.9 s) | `python tools/generate_voice.py --voice lessac` |
| `02_lessac_pitch+3.wav` | lessac, 3 semitones higher (PROVISIONAL DEFAULT) (11.6 s) | `python tools/generate_voice.py --voice lessac --pitch 3` |
| `02_lessac_pitch+5.wav` | lessac, 5 semitones higher (very cute / cartoonish) (11.5 s) | `python tools/generate_voice.py --voice lessac --pitch 5` |
| `03_alba.wav` | Scottish-English female (~204 Hz) (13.5 s) | `python tools/generate_voice.py --voice alba` |
| `03_alba_pitch+3.wav` | alba, 3 semitones higher (13.4 s) | `python tools/generate_voice.py --voice alba --pitch 3` |
| `04_jenny.wav` | British female, expressive (~208 Hz) (10.5 s) | `python tools/generate_voice.py --voice jenny` |
| `04_jenny_pitch+3.wav` | jenny, 3 semitones higher (10.5 s) | `python tools/generate_voice.py --voice jenny --pitch 3` |
| `05_hfc_female.wav` | US female, already high (~252 Hz) (13.3 s) | `python tools/generate_voice.py --voice hfc_female` |
| `05_hfc_female_pitch+2.wav` | hfc_female, 2 semitones higher (13.4 s) | `python tools/generate_voice.py --voice hfc_female --pitch 2` |
| `06_libritts54.wav` | LibriTTS-R speaker 54, high voice (~276 Hz) (9.0 s) | `python tools/generate_voice.py --voice libritts_r --speaker 54` |
| `06_libritts24_pitch+3.wav` | LibriTTS-R speaker 24 (~166 Hz) + 3 semitones -> fairly gender-neutral (9.3 s) | `python tools/generate_voice.py --voice libritts_r --speaker 24 --pitch 3` |
| `07_lessac_robot.wav` | lessac with monotone robot effect (11.3 s) | `python tools/generate_voice.py --voice lessac --effect robot` |
| `07_lessac_pitch+3_robot.wav` | lessac +3 semitones with robot effect (11.1 s) | `python tools/generate_voice.py --voice lessac --pitch 3 --effect robot` |

After choosing: run the command in the last column, then `python tools/upload_assets.py` and play a test round. The current assets/sounds set is PROVISIONAL (lessac +3).
