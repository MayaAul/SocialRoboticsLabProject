# ELMO Card Game: study software

Software for the HRI course study *"Making Decisions Together with a Social Robot in a Card Game"*
(Social Robotics and HRI, IST Lisbon, 2026/27).

The participant plays on an **iPad (Safari)**. A Python server on the **team laptop** does four things:
- serves the iPad page,
- runs the fixed 10-round sequence **autonomously**,
- drives **ELMO** through its REST API,
- logs everything.

The experimenter panel (laptop browser) is only for setup and emergencies. The two conditions
differ **only** in the suggestion sentence:

| | Suggestion (only manipulated element) |
|---|---|
| Condition 1 = assertive | "It is card number {X}!" |
| Condition 2 = suggestive | "I was thinking about card number {X}! What do you think?" |

Everything else is identical in both conditions: voice, eyes, head motion, timing, nod, reactions,
intro and closing.

---

## 1. Folder structure

```
ElmoCardGame/
├── run.py                  start the server (mock or real robot)
├── app/                    game state machine, server (Flask), logging, allocation, sequence checks
├── web/                    participant.html (iPad), experimenter.html (panel), calibration.html
├── robot/                  ElmoV2API.py (vendored, unchanged), safe_robot.py (timeouts, clamping,
│                           background worker), mock_robot.py, discovery.py (find ELMO)
├── config/                 sequence.json (SOURCE OF TRUTH), allocation.json, robot.json (angles,
│                           volume, screen), utterances.json (verbatim texts), game.json (timings)
├── assets/sounds/          cg_*.wav + durations.json      (rendered by tools/generate_voice.py)
├── assets/eyes/            cg_eyes_*.gif (+ .mp4), previews/ (rendered by tools/generate_eyes.py)
├── voice_samples/          candidate voices to listen to + README.md
├── tools/                  generate_voice.py, generate_voice_samples.py, generate_eyes.py,
│                           upload_assets.py, check_sequence.py, find_elmo.py
├── tests/                  pytest: unit tests + end-to-end mock sessions
├── docs/                   state_machine.tex, sequence_diagram.tex (TikZ standalone), diagrams.md
└── logs/                   created at runtime (participants/*.csv, test/*.csv, events.jsonl)
```

## 2. Quick start at home (no robot)

```bash
python -m venv venv
venv\Scripts\activate            # Windows   (Linux/macOS: source venv/bin/activate)
pip install -r requirements.txt
python run.py --mock --mock-audio   # robot commands are printed, sounds play on the laptop
```

Open `http://localhost:8080/experimenter`, enter `TEST`, choose a condition and press **Start session**.
Then open `http://localhost:8080/` in a second window: this is the participant page. You can also
open it on the iPad with the laptop IP printed in the console.

## 3. Installation (team laptop)

- Python **3.10 or 3.11** (the course README asks for 3.8–3.11 on the client). On Windows, install
  it from python.org and tick "Add to PATH". Then run `py -3.11 -m venv venv`.
- Runtime dependencies: `pip install -r requirements.txt` (only Flask and requests).
- Only to (re)generate voices and eyes or run the tests: `pip install -r requirements-tools.txt`.
  You also need **ffmpeg** for pitch shifting:
  - Windows: `winget install Gyan.FFmpeg`
  - macOS: `brew install ffmpeg`
  - Linux: the distro package.
- Windows firewall: the first time you run `python run.py`, allow Python on **private networks**.
  Also set the lab network's profile to *Private*. Otherwise the iPad cannot reach the laptop.

## 4. Network setup in the lab

- ELMO is connected **by cable** to the course router (course README). The laptop must be on the
  same router network, either by cable or over the router's Wi-Fi.
- The **iPad must be able to reach the laptop**. The iPad never talks to ELMO directly.
  - **Preferred:** the iPad joins the router's Wi-Fi.
  - **If the router has no Wi-Fi:** the laptop is wired to the router and also opens a hotspot
    (Windows: *Settings → Network → Mobile hotspot*). The iPad joins the hotspot and uses the
    hotspot IP, usually `http://192.168.137.1:8080/`. The laptop then reaches both networks.
    Windows may refuse to start a hotspot without an internet connection, so test this in advance.
  - **Last resort:** run the participant page in a browser on a touchscreen laptop.
- Lab 0 has **no Ethernet wall sockets**, so the router has no internet unless a laptop shares its
  connection (course README). The game does not need internet: voices and eyes are pre-rendered.
- The server listens on port **8080** (`config/game.json` or `--port`). The console shows the URLs
  to use.

## 5. Finding ELMO

```bash
python tools/find_elmo.py                  # UDP broadcast "ruarobot" -> "iamarobot;...", like the course script
python run.py --robot-ip 192.168.x.y       # or: python run.py --discover
```

You can also write `robot_ip` into `config/robot.json`. Every robot call has a timeout
(`request_timeout_s`, default 2 s). A connection error is logged (`robot_error` event and
`robot_errors` column) and the game continues.

## 6. Assets: voice, eyes, upload

**Voice (provisional).** `assets/sounds` currently contains **lessac, +3 semitones**. This is my
best guess and is **PROVISIONAL**: the panel shows a warning until you re-render.
1. Listen to `voice_samples/*.wav`. The list of files is in `voice_samples/README.md`.
2. Render the chosen voice with the command from the last column of that README, for example
   ```bash
   python tools/generate_voice.py --voice amy --pitch 3
   ```
   This renders all 10 utterance files (intro, 3 assertive, 3 suggestive, right, wrong, closing)
   plus `durations.json`.
3. **Whenever a text in `config/utterances.json` changes, re-render.** The cards stay locked
   for the rendered duration, and the panel warns if a text and its WAV no longer match.

Piper voice models (about 60 MB each) are downloaded once to `tools/piper_models/`. After that,
everything runs offline.

**Eyes.** `python tools/generate_eyes.py [--width W --height H] [--mp4]` creates big, glossy,
anime-style eyes. The default size, 960x540 (16:9), comes from the elmo-v2 setup, which rotates
a 1080x1920 panel to landscape; the robot page scales the image to full height on black.
The files are:
- `cg_eyes_idle.gif`: blinks now and then;
- `cg_eyes_happy.gif`: "^^" eyes with sparkles, hearts and blush;
- `cg_eyes_sad.gif`: teary eyes with falling drops;
- `cg_eyes_look_left.gif` and `cg_eyes_look_right.gif`: optional.

To preview them, open `assets/eyes/previews/eyes_preview.png` or `assets/eyes/previews/index.html`.

**Upload to ELMO** (scp; the password is in the course README):
```bash
python tools/upload_assets.py --robot-ip 192.168.x.y           # sounds -> static/sounds, GIFs -> static/images
python tools/upload_assets.py --robot-ip 192.168.x.y --videos  # also the MP4s -> static/videos
```
All file names start with `cg_`, so they cannot collide with other groups' files on the shared
robots. Robots can be reset between groups, so **re-upload on every lab day**. The panel shows
"missing on robot" whenever the robot's file lists are available.

## 7. Calibration (in the lab, before the first participant)

Open `http://localhost:8080/calibration` (no session may be running):
1. Click **Prepare robot**. This turns torque on, switches off `look_around` and `blush`, sets the
   volume, shows the idle eyes and turns the head to the participant.
2. Use the ±1/±5 buttons or sliders to point the head at **card 1 (left), card 2, card 3** and at
   the **participant**, and save each pose. Find out the pan sign first: which direction is the
   participant's left?
3. Tune the **nod**: tilt delta and hold time. The firmware applies a new target only about once
   per second, so keep holds ≥ 0.8 s.
4. Set the **volume** so it is clearly audible from the participant's seat, then **Save**. The
   protocol requires the same value for everybody.
5. Play each sound and show each eye animation once on the robot.

All values go to `config/robot.json`, and the previous version is kept as `robot.json.bak`.
Angles are always clamped:
- `limits` in robot.json: pan ±35°, tilt ±12°;
- firmware limits: ±40° and ±15°.

Moves are interpolated in small steps. Never push the head by hand while torque is on, because
the neck is fragile.

## 8. Running a session (matches the Conduction Protocol)

1. Start the server with the real robot and open the panel. Check that:
   - the robot is *connected*;
   - "Checks" shows no warnings;
   - the sequence version in the header matches Appendix B.

   Then run `python tools/check_sequence.py`; it must end with `RESULT: OK`.
2. Do a **test round**: ID `TEST`, choose the condition and play. The logs go to `logs/test/`, never
   to a participant file. Press **End session**, then **Ready for next participant**.
3. The iPad stays on `http://<laptop-ip>:8080/`. Use landscape orientation. Recommended settings:
   - add the page to the Home Screen for full-screen mode;
   - set *Auto-Lock: Never*;
   - turn on *Guided Access* (Settings → Accessibility) so the participant cannot leave the page.

   The page blocks zoom and scrolling, ignores double taps and uses large cards.
4. Enter the **participant ID** (for example `P07`) and click **Look up**. The panel shows only
   "Condition 1/2" (1 = assertive, 2 = suggestive). Click **Start session**. Then:
   - ELMO introduces itself;
   - the 10 rounds and the closing run autonomously;
   - the iPad shows "The game is over. Thank you for playing!".
5. **Replacement IDs (P21+)**: enter e.g. `P21`, type the voided ID into "Replaces voided ID" and
   click **Register**. P21 then gets the voided ID's condition, and the mapping is saved to
   `config/allocation.json` (`replacements`).
6. Panel controls during the game. Every use is logged with a time stamp and the round.

   | Control | What it does |
   |---|---|
   | **Pause / Resume** | Pause takes effect at the next step and locks the cards immediately. After resuming, decision time restarts and the round is flagged as an anomaly. |
   | **Repeat last utterance** | Replays the last sound. While waiting for a tap, the cards relock until the replay is over. |
   | **Skip robot action** | Interrupts a robot action or wait that hangs. |
   | **Mark anomaly** | Writes your note into the current round's CSV row and the event log. |
   | **End session** | Writes a partial row and logs `session_end` with the reason. |

Round flow, identical in both conditions:
1. ELMO turns its head to card X, speaks the suggestion and turns back.
2. The cards stay **locked** until the known WAV duration + audio latency (0.3 s) + margin (0.4 s)
   is over.
3. The participant taps a card. Only the first valid tap counts.
4. ELMO nods.
5. All cards flip, the iPad shows "The right card was card number Y!", and ELMO plays the
   right/wrong reaction with happy/sad eyes.
6. The iPad shows "Hearts found: n/10".

The suggestion is spoken only, never shown on the iPad.

## 9. Logs and data protection

`logs/participants/P07.csv` has one row per round:

| Columns | Content |
|---|---|
| `participant_id`, `condition` (1/2), `condition_name`, `session_id`, `round` | Who and when |
| `heart_pos`, `suggested_card`, `robot_correct` | Fixed sequence |
| `chosen_card`, `followed_robot`, `participant_correct`, `after_robot_error` | Choice and compliance |
| `unlock_ts`, `tap_ts`, `decision_time_ms`, `decision_time_client_ms` | Timing |
| `score_after` | Score |
| `repeats`, `pauses`, `skips`, `robot_errors`, `ignored_taps`, `anomaly`, `anomaly_notes` | Quality flags |
| `sequence_version`, `app_version` | Versions |

Booleans are 0/1.
- `decision_time_ms` is measured on the server, from unlock until the tap arrives.
- `decision_time_client_ms` is measured on the iPad, from the moment the cards are visibly
  unlocked until the touch. It excludes the polling and network delay (≤ ~0.2 s), so **use it for
  the analysis** and fall back to the server value if it is empty.

`logs/events.jsonl` is an append-only event log with one JSON object per line:
- server start;
- session start (with the sequence hash and voice) and session end (reason, score, compliance);
- every phase change, utterance, tap and ignored tap;
- every panel action, pause/resume/skip, anomaly and robot error, plus connection changes.

Two rules protect the data:
- **Files are never overwritten.** A participant file is created exclusively. If `P07.csv`
  already exists, the start is refused; an explicit *re-run* creates `P07_run2.csv`.
- **Only pseudonymous IDs** (P01, ...) are logged. There are no names, audio or video. Consent
  forms are stored separately.

After the session, after any withdrawal decision, copy the participant CSVs and `events.jsonl`
to the course **GitLab** data folder. For a withdrawal, delete that ID's file and its lines in
the events log before uploading. `logs/` is git-ignored on purpose, so test data cannot be
committed by accident.

## 10. Accuracy sequence (source of truth: `config/sequence.json`)

The sequence was generated by `Study/ethics/gen_study_tables.py` (v2: the first error is not
before round 4) with `random.Random(2026)`, **seed 2026**, first valid candidate #600.

| Round | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 |
|---|---|---|---|---|---|---|---|---|---|---|
| Heart at card | 1 | 2 | 1 | 3 | 3 | 1 | 1 | 2 | 2 | 3 |
| ELMO suggests | 1 | 2 | 1 | **2** | 3 | 1 | **3** | 2 | **1** | 3 |
| ELMO correct | ✓ | ✓ | ✓ | ✗ | ✓ | ✓ | ✗ | ✓ | ✗ | ✓ |

The sequence meets all of these:
- 7/10 correct, first error in round 4, never two errors in a row, no error in round 10;
- errors not evenly spaced (gaps 3 and 2);
- hearts 4/3/3 and suggestions 4/3/3;
- the wrong suggestions point to three different cards (2, 3, 1);
- no position more than twice in a row.

To verify, run `python tools/check_sequence.py`. It checks the constraints, Appendix B and the
Phase 4 table of `Conduction_Protocol.tex`, and the allocation list against Appendix A.

## 11. Tests

```bash
pip install -r requirements-tools.txt
python -m pytest -q
```

The unit tests cover:
- sequence constraints, protocol tables and generator output;
- condition lookup and replacements;
- compliance and decision time;
- CSV no-overwrite;
- the state machine: locking until speech end, double and early taps, pause/resume, repeat,
  abort, robot failures, and that conditions differ only in the suggestion.

The end-to-end tests run two full 10-round mock sessions (P01 assertive, P02 suggestive) through
the Flask test client and check the CSV contents.

## 12. Troubleshooting

| Problem | What to do |
|---|---|
| iPad cannot open the page | Same network? Use the laptop IP (not `localhost`). Windows firewall: allow Python on private networks. Network profile must be *Private*. |
| "robot NOT reachable" | Is ELMO switched on and the cable plugged in? Run `python tools/find_elmo.py`. Ping the IP. The game keeps running and logs errors. |
| No sound from ELMO | Did you upload the assets (panel "missing on robot")? Check the volume. Check the robot speakers with `play_sound` of the robot's own `correct.wav`. |
| Eyes do not change | Upload the GIFs (`static/images`). Check that the robot's own `normal.png` shows. |
| Head moves on its own / love eyes on touch | `look_around` / `blush` behaviours: click **Prepare robot** (done automatically at session start). |
| Cards unlock before ELMO finishes | Increase `audio_start_latency_s` (robot.json) or `speech_end_margin_s` (game.json). Make sure `durations.json` belongs to the uploaded WAVs. |
| Nod not visible | Increase hold time (≥ 1 s) and/or tilt delta in the calibration page. |
| Server crashed mid-session | Rows up to the last completed round are in the CSV. Mark the ID void and use a replacement ID. |

## 13. Known limitations and assumptions

- **No speech-end callback from ELMO.** Locking relies on the known WAV duration plus a latency
  and a margin. Measure the real latency in the lab with a stopwatch or by ear, then adjust
  `audio_start_latency_s`.
- **Head timing.** Firmware details come from `idmind-robotics/elmo-v2` HEAD:
  - the pan/tilt driver loop applies new targets only about once per second;
  - the servos smooth the motion over ~1–2 s;
  - our small-step interpolation is a safety measure and does not create a smooth trajectory.

  `settle_s` (1.0 s) is the time we wait before speaking. The lab robot may run a different
  firmware version; the course API's `play_audio` does not exist in HEAD, and we use only
  `play_sound`.
- **Speech.** ELMO has no TTS op in the REST API. The elmo-v2 repo has a `driver_speech.py`
  using `gtts-cli`, but it needs **internet** and is not exposed by `robot_api.py`. That is why
  we use pre-rendered WAVs. Check on the robot (`ssh`, `robot_api.py`) whether the lab firmware
  differs.
- **Screen.** The resolution is assumed to be 16:9 (from the elmo-v2 setup) and must be verified
  on the robot. The image is shown at full height on black, so a different aspect ratio only
  adds side bars.
- **Polling.** The iPad polls every 150 ms, so the visible unlock can lag the server unlock by up
  to ~0.2 s. The client-side decision time corrects for this.
- **Pause** only acts at the next step: a sentence that is already playing continues.
- **Experimenter panel** has no password. Do not open it on the iPad.
- **Flask development server** is enough for one iPad and one panel on a local network.

## 14. Attribution and licenses

- `robot/ElmoV2API.py`: unchanged copy from the SRHRI course repository
  (https://github.com/S-Andrade/Robots/tree/main/Elmo). Firmware behaviour was read from
  https://github.com/idmind-robotics/elmo-v2.
- Voices: [Piper TTS](https://github.com/rhasspy/piper) (MIT) with voices from
  [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices). Each voice's
  `MODEL_CARD` lists its dataset and license; check it before publishing audio.

## 15. Diagrams

The TikZ versions for the paper are in `docs/` (standalone, single ACM column). The Mermaid
versions are below and in `docs/diagrams.md`.

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> Intro: start (participant ID -> condition)
    Intro --> Round: r = 1
    state Round {
        [*] --> Suggest
        Suggest --> Locked: head at card X, play suggestion
        Locked --> AwaitTap: t >= d_wav + latency + margin (unlock)
        AwaitTap --> Acknowledge: first valid tap (later taps ignored)
        Acknowledge --> Reveal: nod done
        Reveal --> ScoreUpdate: reaction done
        ScoreUpdate --> [*]
    }
    Round --> Round: r < 10, r++
    Round --> Closing: r = 10
    Closing --> End
    End --> [*]
    Round --> Paused: pause (cards locked)
    Paused --> Round: resume
    Round --> Aborted: end session
    Paused --> Aborted: end session
    Aborted --> End: partial CSV row written
```

```mermaid
sequenceDiagram
    participant I as iPad (Safari)
    participant S as Server
    participant E as ELMO
    participant L as Logger
    S->>L: round_start
    S->>E: set_pan / set_tilt (card X)
    S->>E: play_sound(suggestion WAV)
    I->>S: GET /api/state (polled every 150 ms)
    S-->>I: cards locked
    Note over S: wait d_wav + latency + margin
    S->>E: set_pan / set_tilt (participant)
    S->>L: unlock_ts
    I->>S: GET /api/state
    S-->>I: cards unlocked
    Note over I: participant taps card C
    I->>S: POST /api/tap (card C, client decision ms)
    S->>L: tap_ts, decision time, followed_robot
    S->>E: set_tilt down / up (nod)
    alt ELMO was right
        S->>E: set_screen(happy eyes) + play_sound(right reaction)
    else ELMO was wrong
        S->>E: set_screen(sad eyes) + play_sound(wrong reaction)
    end
    I->>S: GET /api/state
    S-->>I: reveal: heart at Y, "The right card was card number Y!"
    S->>L: CSV row (score_after)
    I->>S: GET /api/state
    S-->>I: "Hearts found: n/10"
```
