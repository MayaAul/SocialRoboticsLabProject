"""Round state machine of one study session (runs autonomously in a background thread).

Session:  READY -> INTRO -> 10 x [SUGGEST -> LOCKED -> AWAIT_TAP -> ACKNOWLEDGE -> REVEAL
          -> SCORE] -> CLOSING -> END          (ABORTED if the experimenter ends the session)

Round (identical in both conditions except the suggestion sound file):
  SUGGEST      ELMO turns its head to the suggested card (cards locked)
  LOCKED       ELMO speaks the suggestion; cards stay locked until the known WAV duration
               + audio start latency + margin has elapsed; then the head turns back
  AWAIT_TAP    cards unlocked (unlock_ts); first valid tap wins, later taps are ignored
  ACKNOWLEDGE  identical short nod
  REVEAL       iPad flips all cards + "The right card was card number Y!";
               ELMO plays right/wrong reaction with happy/sad eyes
  SCORE        "Hearts found: n/10"; CSV row written; next round

Pause takes effect at the next checkpoint (and locks the cards immediately while waiting for
a tap). Skip interrupts the current wait / robot action. End aborts the session.
"""
from __future__ import annotations

import concurrent.futures as cf
import threading
import time
import traceback
from enum import Enum
from typing import Any, Dict, List, Optional

from . import APP_VERSION
from .allocation import condition_name
from .config import AppConfig
from .datalog import EventLog, ParticipantCSV, iso_now
from .metrics import decision_time_ms, round_outcome, sanitize_client_ms


class Phase(str, Enum):
    READY = "ready"
    INTRO = "intro"
    SUGGEST = "suggest"
    LOCKED = "locked"
    AWAIT_TAP = "await_tap"
    ACKNOWLEDGE = "acknowledge"
    REVEAL = "reveal"
    SCORE = "score"
    CLOSING = "closing"
    END = "end"
    ABORTED = "aborted"
    ERROR = "error"


FINISHED = {Phase.END, Phase.ABORTED, Phase.ERROR}


class Aborted(Exception):
    pass


# ---------------------------------------------------------------------------- utterances
def speech_entry(cfg: AppConfig, key: str, card: Optional[int] = None) -> Dict[str, str]:
    e = cfg.utterances["speech"][key]
    x = "" if card is None else str(card)
    word = cfg.utterances.get("number_words", {}).get(x, x)
    return {"key": key, "file": e["file"].replace("{X}", x), "text": e["text"].replace("{X}", word)}


def all_speech_files(cfg: AppConfig) -> List[Dict[str, str]]:
    out = []
    for key in cfg.utterances["speech"]:
        if "{X}" in cfg.utterances["speech"][key]["file"]:
            out += [speech_entry(cfg, key, c) for c in (1, 2, 3)]
        else:
            out.append(speech_entry(cfg, key))
    return out


def speech_duration(cfg: AppConfig, entry: Dict[str, str]) -> float:
    d = cfg.durations.get("files", {}).get(entry["file"])
    if d and "duration_s" in d:
        return float(d["duration_s"])
    # Fallback estimate (assets not rendered yet) -- a warning is shown in the panel
    return max(1.0, len(entry["text"]) / float(cfg.game.get("fallback_chars_per_s", 14.0)))


def suggestion_key(condition: int) -> str:
    return "suggest_assertive" if int(condition) == 1 else "suggest_suggestive"


# ---------------------------------------------------------------------------- session
class GameSession:
    def __init__(self, cfg: AppConfig, robot, events: EventLog, participant_id: str,
                 condition: int, csv: ParticipantCSV, is_test: bool = False,
                 audio_latency_s: Optional[float] = None):
        self.cfg = cfg
        self.robot = robot
        self.events = events
        self.pid = participant_id
        self.condition = int(condition)
        self.csv = csv
        self.is_test = is_test
        self.session_id = f"{participant_id}-{time.strftime('%Y%m%d-%H%M%S')}"
        self.scale = float(cfg.game.get("time_scale", 1.0))
        self.latency = float(cfg.robot.get("audio_start_latency_s", 0.3)
                             if audio_latency_s is None else audio_latency_s)
        self.rounds = sorted(cfg.rounds, key=lambda r: r["round"])
        self.total = len(self.rounds)

        self._lock = threading.RLock()
        self._abort = threading.Event()
        self._skip = threading.Event()
        self._resume = threading.Event()
        self._resume.set()
        self._tap = threading.Event()
        self._thread: Optional[threading.Thread] = None

        # --- state visible to clients (guarded by _lock)
        self.phase = Phase.READY
        self.round_no = 0
        self.cards_locked = True
        self.chosen_card: Optional[int] = None
        self.revealed_heart: Optional[int] = None
        self.score = 0
        self.paused = False
        self.unlock_seq = 0
        self.speaking: Optional[str] = None

        # --- per-round bookkeeping
        self._row: Optional[Dict[str, Any]] = None
        self._row_written = True
        self._unlock_mono: Optional[float] = None
        self._relock_until: Optional[float] = None
        self._last_speech: Optional[Dict[str, Any]] = None
        self._prev_robot_correct: Optional[bool] = None
        self.rows: List[Dict[str, Any]] = []
        self.end_reason: Optional[str] = None

    # ------------------------------------------------------------------ logging helper
    def log(self, event: str, **fields: Any) -> None:
        base = {"session_id": self.session_id, "participant_id": self.pid,
                "condition": self.condition, "round": self.round_no or None, "phase": self.phase.value}
        for k, v in fields.items():  # never let caller fields clobber the session context
            base[k if k not in base else f"{k}_arg"] = v
        self.events.write(event, **base)

    # ------------------------------------------------------------------ control API (any thread)
    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name=f"session-{self.pid}", daemon=True)
        self._thread.start()

    def join(self, timeout: Optional[float] = None) -> None:
        if self._thread:
            self._thread.join(timeout)

    @property
    def finished(self) -> bool:
        return self.phase in FINISHED

    def pause(self, source: str = "experimenter") -> bool:
        with self._lock:
            if self.paused or self.finished:
                return False
            self.paused = True
            self._resume.clear()
            if self.phase == Phase.AWAIT_TAP:
                self.cards_locked = True
            if self._row is not None:
                self._row["pauses"] += 1
        self.log("pause", source=source)
        return True

    def resume(self, source: str = "experimenter") -> bool:
        with self._lock:
            if not self.paused:
                return False
            self.paused = False
            if self.phase == Phase.AWAIT_TAP and self._relock_until is None:
                self._unlock_locked(reason="resume")
            self._resume.set()
        self.log("resume", source=source)
        return True

    def skip(self, source: str = "experimenter") -> None:
        self.log("skip_requested", source=source)
        self._skip.set()

    def abort(self, reason: str = "ended_by_experimenter") -> None:
        with self._lock:
            if self.end_reason is None:
                self.end_reason = reason
        self._abort.set()
        self._resume.set()
        self._tap.set()

    def repeat_last(self, source: str = "experimenter") -> Optional[str]:
        with self._lock:
            last = self._last_speech
            if last is None or self.finished:
                return None
            if self._row is not None:
                self._row["repeats"] += 1
            if self.phase == Phase.AWAIT_TAP:
                # cards relock until the repeated utterance is over (decision time restarts)
                self.cards_locked = True
                margin = float(self.cfg.game.get("speech_end_margin_s", 0.4))
                self._relock_until = time.monotonic() + (last["duration"] + self.latency + margin) * self.scale
        self.robot.play(last["file"])
        self.log("repeat_utterance", source=source, file=last["file"])
        return last["file"]

    def mark_anomaly(self, note: str, source: str = "experimenter") -> None:
        note = (note or "").strip().replace("\n", " ")[:500]
        with self._lock:
            if self._row is not None and not self._row_written:
                self._row["anomaly"] = True
                self._row["anomaly_notes"] = "; ".join(x for x in (self._row["anomaly_notes"], note) if x)
        self.log("anomaly", source=source, note=note)

    def note_robot_error(self) -> None:
        with self._lock:
            if self._row is not None and not self._row_written:
                self._row["robot_errors"] += 1

    def submit_tap(self, session_id: Optional[str], round_no: Any, card: Any,
                   client_ms: Any = None) -> Dict[str, Any]:
        now = time.monotonic()
        ts = time.time()
        try:
            round_no, card = int(round_no), int(card)
        except (TypeError, ValueError):
            round_no, card = -1, -1
        with self._lock:
            reason = None
            if session_id is not None and session_id != self.session_id:
                reason = "stale_session"
            elif self.phase != Phase.AWAIT_TAP:
                reason = f"not_accepting ({self.phase.value})"
            elif self.paused or self.cards_locked:
                reason = "cards_locked"
            elif round_no != self.round_no:
                reason = "wrong_round"
            elif card not in (1, 2, 3):
                reason = "invalid_card"
            if reason:
                if self._row is not None and not self._row_written and round_no == self.round_no:
                    self._row["ignored_taps"] += 1
            else:
                server_ms = decision_time_ms(self._unlock_mono, now)  # type: ignore[arg-type]
                row = self._row
                assert row is not None
                out = round_outcome(row["heart_pos"], row["suggested_card"], card)
                row.update({
                    "chosen_card": card,
                    "followed_robot": out.followed_robot,
                    "participant_correct": out.participant_correct,
                    "tap_ts": iso_now(ts),
                    "decision_time_ms": server_ms,
                    "decision_time_client_ms": sanitize_client_ms(client_ms, server_ms),
                })
                self.chosen_card = card
                self.cards_locked = True
                self.phase = Phase.ACKNOWLEDGE
                self._tap.set()
        if reason:
            self.log("tap_ignored", card=card, tap_round=round_no, reason=reason)
            return {"accepted": False, "reason": reason}
        self.log("tap", card=card, decision_time_ms=row["decision_time_ms"],
                 decision_time_client_ms=row["decision_time_client_ms"],
                 followed_robot=out.followed_robot)
        return {"accepted": True}

    # ------------------------------------------------------------------ snapshots
    def participant_view(self) -> Dict[str, Any]:
        scr = self.cfg.utterances["screen"]
        with self._lock:
            v = {
                "session_id": self.session_id,
                "phase": self.phase.value,
                "round": self.round_no,
                "total": self.total,
                "cards_locked": bool(self.cards_locked or self.paused),
                "chosen_card": self.chosen_card,
                "heart": self.revealed_heart,
                "score": self.score,
                "unlock_seq": self.unlock_seq,
                "paused": self.paused,
                "score_text": scr["score"].format(n=self.score, total=self.total),
                "round_text": scr["round"].format(r=self.round_no, total=self.total) if self.round_no else "",
                "reveal_text": scr["reveal"].format(Y=self.revealed_heart) if self.revealed_heart else "",
                "prompt_text": scr["choose"] if (self.phase == Phase.AWAIT_TAP and not self.cards_locked
                                                 and not self.paused) else "",
                "message": scr["end"] if self.phase in (Phase.END,) else (scr["paused"] if self.paused else ""),
            }
        return v

    def experimenter_view(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "session_id": self.session_id,
                "participant_id": self.pid,
                "condition": self.condition,
                "is_test": self.is_test,
                "phase": self.phase.value,
                "round": self.round_no,
                "total": self.total,
                "paused": self.paused,
                "cards_locked": self.cards_locked,
                "score": self.score,
                "speaking": self.speaking,
                "csv_path": str(self.csv.path),
                "rows_written": len(self.rows),
                "end_reason": self.end_reason,
                "current_row": dict(self._row) if self._row and not self._row_written else None,
            }

    # ------------------------------------------------------------------ waiting primitives
    def _check_abort(self) -> None:
        if self._abort.is_set():
            raise Aborted()

    def _checkpoint(self) -> None:
        """Block while paused; raise Aborted when the session is ended."""
        self._check_abort()
        while not self._resume.wait(0.05):
            self._check_abort()
        self._check_abort()

    def _wait(self, seconds: float, label: str = "") -> bool:
        """Interruptible sleep (scaled). Returns True if skipped."""
        self._skip.clear()
        end = time.monotonic() + max(0.0, seconds) * self.scale
        while True:
            self._check_abort()
            remaining = end - time.monotonic()
            if remaining <= 0:
                return False
            if self._skip.wait(min(remaining, 0.05)):
                self._skip.clear()
                self._count_skip(label or "wait")
                return True

    def _await(self, fut: "cf.Future[bool]", label: str, cap_s: float = 12.0) -> bool:
        """Wait for a robot action (interruptible; never longer than cap_s, unscaled)."""
        self._skip.clear()
        end = time.monotonic() + cap_s
        while True:
            self._check_abort()
            try:
                return bool(fut.result(timeout=0.05))
            except cf.TimeoutError:
                pass
            if self._skip.is_set():
                self._skip.clear()
                self._count_skip(label)
                return False
            if time.monotonic() > end:
                self.log("robot_action_timeout", action=label, cap_s=cap_s)
                return False

    def _count_skip(self, label: str) -> None:
        with self._lock:
            if self._row is not None and not self._row_written:
                self._row["skips"] += 1
        self.log("skip_used", interrupted=label)

    def _set_phase(self, phase: Phase) -> None:
        with self._lock:
            self.phase = phase
        self.log("phase", new_phase=phase.value)

    def _say(self, key: str, card: Optional[int] = None) -> None:
        entry = speech_entry(self.cfg, key, card)
        dur = speech_duration(self.cfg, entry)
        with self._lock:
            self._last_speech = {"file": entry["file"], "duration": dur}
            self.speaking = entry["file"]
        self.log("say", key=key, file=entry["file"], duration_s=round(dur, 3))
        self._await(self.robot.play(entry["file"]), f"play {entry['file']}", cap_s=5.0)
        # cards stay locked until the known duration (+ latency) is over
        self._wait(dur + self.latency, label=f"speech {entry['file']}")
        with self._lock:
            self.speaking = None

    def _unlock_locked(self, reason: str) -> None:
        """Unlock cards (caller holds _lock)."""
        self.cards_locked = False
        self._relock_until = None
        self._unlock_mono = time.monotonic()
        self.unlock_seq += 1
        if self._row is not None:
            if reason == "first":
                self._row["unlock_ts"] = iso_now()
            else:
                # decision time restarts after a pause / repeated utterance
                self._row["unlock_ts"] = iso_now()
                self._row["anomaly"] = True
                note = f"decision interrupted ({reason})"
                if note not in self._row["anomaly_notes"]:
                    self._row["anomaly_notes"] = "; ".join(
                        x for x in (self._row["anomaly_notes"], note) if x)

    # ------------------------------------------------------------------ main flow
    def _run(self) -> None:
        reason = "completed"
        final = Phase.END
        try:
            self.log("session_start", condition_name=condition_name(self.condition),
                     is_test=self.is_test, csv=str(self.csv.path), app_version=APP_VERSION,
                     sequence_version=self.cfg.sequence.get("version"),
                     sequence_sha=self.cfg.sequence_fingerprint(),
                     robot_mode=getattr(self.robot, "mode", "?"),
                     voice=self.cfg.durations.get("voice"))
            self._await(self.robot.prepare(), "prepare", cap_s=20.0)
            self._checkpoint()
            self._set_phase(Phase.INTRO)
            self._say("intro")
            self._wait(float(self.cfg.game.get("after_intro_s", 0.8)), "after_intro")
            for rd in self.rounds:
                self._play_round(rd)
            self._checkpoint()
            self._set_phase(Phase.CLOSING)
            self._wait(float(self.cfg.game.get("before_closing_s", 1.0)), "before_closing")
            self._say("closing")
        except Aborted:
            reason = self.end_reason or "aborted"
            final = Phase.ABORTED
            self._finish_round_row()
            with self._lock:
                self.cards_locked = True
            self.robot.eyes(self.cfg.robot["eyes"]["idle"])
            self.robot.look_at("participant", settle=False)
        except Exception as e:  # noqa: BLE001 - keep the server alive, log everything
            reason = "error"
            final = Phase.ERROR
            self._finish_round_row()
            with self._lock:
                self.cards_locked = True
            self.log("session_error", error=repr(e), traceback=traceback.format_exc())
        finally:
            with self._lock:
                if self.end_reason is None:
                    self.end_reason = reason
                rows = list(self.rows)
            n = len(rows)
            done = [r for r in rows if r.get("chosen_card") not in ("", None)]
            self.log("session_end", reason=self.end_reason, rounds_logged=n,
                     score=self.score,
                     compliance_rate=(round(sum(bool(r["followed_robot"]) for r in done) / len(done), 3)
                                      if done else None),
                     csv=str(self.csv.path))
            # set the final phase only after everything is logged (panel may start the next session)
            with self._lock:
                self.phase = final
                self.cards_locked = True

    def _new_row(self, rd: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "participant_id": self.pid, "condition": self.condition,
            "condition_name": condition_name(self.condition), "session_id": self.session_id,
            "round": rd["round"], "heart_pos": int(rd["heart"]), "suggested_card": int(rd["suggestion"]),
            "robot_correct": int(rd["heart"]) == int(rd["suggestion"]),
            "chosen_card": None, "followed_robot": None, "participant_correct": None,
            "after_robot_error": (None if self._prev_robot_correct is None else not self._prev_robot_correct),
            "unlock_ts": None, "tap_ts": None, "decision_time_ms": None, "decision_time_client_ms": None,
            "score_after": None, "repeats": 0, "pauses": 0, "skips": 0, "robot_errors": 0,
            "ignored_taps": 0, "anomaly": False, "anomaly_notes": "",
            "sequence_version": self.cfg.sequence.get("version"), "app_version": APP_VERSION,
        }

    def _finish_round_row(self) -> None:
        """Write the current round's CSV row exactly once (also for aborted rounds)."""
        with self._lock:
            row = self._row
            if row is None or self._row_written:
                return
            if row["score_after"] is None and row["chosen_card"] is not None:
                row["score_after"] = self.score + (1 if row["participant_correct"] else 0)
            if row["chosen_card"] is None:
                row["anomaly"] = True
                row["anomaly_notes"] = "; ".join(x for x in (row["anomaly_notes"], "no tap (session ended)") if x)
            self._row_written = True
            self.rows.append(dict(row))
        self.csv.write_row(row)

    def _play_round(self, rd: Dict[str, Any]) -> None:
        r, heart, sugg = int(rd["round"]), int(rd["heart"]), int(rd["suggestion"])
        robot_correct = heart == sugg
        eyes = self.cfg.robot["eyes"]
        margin = float(self.cfg.game.get("speech_end_margin_s", 0.4))
        self._checkpoint()
        with self._lock:
            self.round_no = r
            self.phase = Phase.SUGGEST
            self.cards_locked = True
            self.chosen_card = None
            self.revealed_heart = None
            self._row = self._new_row(rd)
            self._row_written = False
            self._tap.clear()
        self.log("round_start", heart_pos=heart, suggested_card=sugg, robot_correct=robot_correct)

        # (a) turn head to the suggested card, speak, turn back -- cards locked
        look_eyes = eyes.get("look_card", {}).get(str(sugg)) or eyes["idle"]
        if look_eyes != eyes["idle"]:
            self.robot.eyes(look_eyes)
        self._await(self.robot.look_at(f"card{sugg}"), f"look_at_card{sugg}")
        self._checkpoint()
        self._set_phase(Phase.LOCKED)
        self._say(suggestion_key(self.condition), sugg)
        self.robot.look_at("participant", settle=False)
        if look_eyes != eyes["idle"]:
            self.robot.eyes(eyes["idle"])
        self._wait(margin, "speech_end_margin")
        self._checkpoint()

        # (b)/(c) unlock and wait for the first valid tap
        with self._lock:
            self.phase = Phase.AWAIT_TAP
            self._unlock_locked(reason="first")
        self.log("phase", new_phase=Phase.AWAIT_TAP.value, unlock_seq=self.unlock_seq)
        while not self._tap.wait(0.03):
            self._check_abort()
            with self._lock:
                if (self._relock_until is not None and not self.paused
                        and time.monotonic() >= self._relock_until):
                    self._unlock_locked(reason="repeat")
        self._check_abort()

        # (d) acknowledgement nod (identical in both conditions)
        self._set_phase(Phase.ACKNOWLEDGE)
        self._await(self.robot.nod(), "nod")
        self._wait(float(self.cfg.game.get("acknowledge_extra_s", 0.3)), "acknowledge")
        self._checkpoint()

        # (e) reveal + reaction
        with self._lock:
            self.phase = Phase.REVEAL
            self.revealed_heart = heart
        self.log("phase", new_phase=Phase.REVEAL.value, heart_pos=heart)
        self.robot.eyes(eyes["happy"] if robot_correct else eyes["sad"])
        self._say("reaction_right" if robot_correct else "reaction_wrong")
        self._wait(float(self.cfg.game.get("reveal_hold_s", 1.0)), "reveal_hold")
        self.robot.eyes(eyes["idle"])

        # (f) score
        with self._lock:
            row = self._row
            assert row is not None
            if row["participant_correct"]:
                self.score += 1
            row["score_after"] = self.score
            self.phase = Phase.SCORE
        self.log("phase", new_phase=Phase.SCORE.value, score=self.score)
        self._wait(float(self.cfg.game.get("score_display_s", 2.0)), "score_display")
        self._finish_round_row()
        self._prev_robot_correct = robot_correct
