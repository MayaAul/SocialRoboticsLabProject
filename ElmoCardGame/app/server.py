"""Flask server: participant iPad page, experimenter panel, calibration page, JSON API."""
from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from flask import Flask, jsonify, request, send_from_directory

from . import APP_VERSION
from .allocation import (AllocationError, is_test_id, lookup_condition, normalize_pid,
                         parse_test_condition, register_replacement)
from .config import EYES_DIR, WEB_DIR, AppConfig
from .datalog import (EventLog, LogExistsError, ParticipantCSV, existing_participant_files,
                      participant_csv_path)
from .game import GameSession, all_speech_files, speech_duration
from .sequence import check_sequence, split_rounds


class GameManager:
    """Owns the robot controller, the event log and the (single) current session."""

    def __init__(self, cfg: AppConfig, robot, audio_latency_s: Optional[float] = None):
        self.cfg = cfg
        self.robot = robot
        self.audio_latency_s = audio_latency_s
        self.events = EventLog(Path(cfg.log_dir) / "events.jsonl")
        self.session: Optional[GameSession] = None
        self._lock = threading.RLock()
        self.warnings = self._preflight()
        self.events.write("server_start", app_version=APP_VERSION,
                          robot_mode=getattr(robot, "mode", "?"), warnings=self.warnings)

    # ------------------------------------------------------------------ robot events
    def on_robot_event(self, event: str, **fields: Any) -> None:
        s = self.session
        if s is not None and not s.finished:
            if event == "robot_error":
                s.note_robot_error()
            s.log(event, **fields)
        else:
            self.events.write(event, **fields)

    # ------------------------------------------------------------------ checks
    def _preflight(self) -> List[str]:
        w: List[str] = []
        try:
            hearts, sugg = split_rounds(self.cfg.rounds)
            for v in check_sequence(hearts, sugg):
                w.append(f"SEQUENCE: {v}")
        except Exception as e:  # noqa: BLE001
            w.append(f"SEQUENCE: cannot read config/sequence.json: {e}")
        files = self.cfg.durations.get("files", {})
        for entry in all_speech_files(self.cfg):
            d = files.get(entry["file"])
            if not (Path(self.cfg.sounds_dir) / entry["file"]).exists():
                w.append(f"SOUND missing locally: {entry['file']} (run tools/generate_voice.py)")
            if not d:
                w.append(f"DURATION unknown for {entry['file']} -> estimated "
                         f"{speech_duration(self.cfg, entry):.1f}s")
            elif d.get("text") != entry["text"]:
                w.append(f"TEXT CHANGED since rendering {entry['file']}: re-run tools/generate_voice.py")
        for name in self.required_images():
            if not (EYES_DIR / name).exists():
                w.append(f"EYES missing locally: {name} (run tools/generate_eyes.py)")
        if self.cfg.durations.get("provisional"):
            w.append("VOICE is the provisional default -- choose the final voice and re-render")
        return w

    def required_sounds(self) -> List[str]:
        return [e["file"] for e in all_speech_files(self.cfg)]

    def required_images(self) -> List[str]:
        eyes = self.cfg.robot["eyes"]
        names = {eyes["idle"], eyes["happy"], eyes["sad"]}
        names |= {v for v in eyes.get("look_card", {}).values() if v}
        return sorted(names)

    # ------------------------------------------------------------------ sessions
    def active(self) -> bool:
        return self.session is not None and not self.session.finished

    def lookup(self, pid: str, test_condition: Any = None) -> Dict[str, Any]:
        pid = normalize_pid(pid)
        if is_test_id(pid):
            out: Dict[str, Any] = {"participant_id": pid, "is_test": True, "existing_logs": []}
            if test_condition not in (None, ""):
                out["condition"] = parse_test_condition(test_condition)
            return out
        cond, how = lookup_condition(pid, self.cfg.allocation)
        existing = [str(p.name) for p in existing_participant_files(self.cfg.log_dir, pid)]
        return {"participant_id": pid, "condition": cond, "source": how, "is_test": False,
                "existing_logs": existing}

    def register_replacement(self, pid: str, replaces: str) -> Dict[str, Any]:
        with self._lock:
            cond = register_replacement(pid, replaces, self.cfg.allocation)
            self.cfg.save_allocation()
        self.events.write("replacement_registered", participant_id=normalize_pid(pid),
                          replaces=normalize_pid(replaces), condition=cond)
        return self.lookup(pid)

    def start(self, pid: str, rerun: bool = False, test_condition: Any = None) -> GameSession:
        with self._lock:
            if self.active():
                raise RuntimeError("a session is already running -- end it first")
            info = self.lookup(pid, test_condition)
            pid = info["participant_id"]
            if info["is_test"]:
                cond = parse_test_condition(test_condition)
            else:
                cond = info["condition"]
                if info["existing_logs"] and not rerun:
                    raise LogExistsError(
                        f"{pid} already has a log file ({', '.join(info['existing_logs'])}). "
                        "Use a replacement ID, or tick 're-run' (the old file is kept).")
            path = participant_csv_path(self.cfg.log_dir, pid, info["is_test"])
            csv = ParticipantCSV(path, allow_suffix=bool(rerun) or info["is_test"])
            s = GameSession(self.cfg, self.robot, self.events, pid, cond, csv,
                            is_test=info["is_test"], audio_latency_s=self.audio_latency_s)
            self.session = s
        s.start()
        return s

    def reset(self) -> None:
        with self._lock:
            if self.active():
                raise RuntimeError("session still running")
            self.session = None
        self.events.write("panel_reset")

    def calibration_allowed(self) -> bool:
        return not self.active() or bool(self.session and self.session.paused)

    # ------------------------------------------------------------------ views
    def experimenter_state(self) -> Dict[str, Any]:
        s = self.session
        return {
            "app_version": APP_VERSION,
            "sequence_version": self.cfg.sequence.get("version"),
            "sequence_sha": self.cfg.sequence_fingerprint(),
            "voice": self.cfg.durations.get("voice"),
            "robot": self.robot.summary(self.required_sounds(), self.required_images()),
            "session": s.experimenter_view() if s else None,
            "warnings": self.warnings,
            "calibration_allowed": self.calibration_allowed(),
            "server_time": time.time(),
        }

    def participant_state(self) -> Dict[str, Any]:
        s = self.session
        poll = int(self.cfg.game.get("client_poll_interval_ms", 150))
        if s is None:
            return {"phase": "idle", "message": self.cfg.utterances["screen"]["waiting"],
                    "cards_locked": True, "poll_ms": poll}
        v = s.participant_view()
        v["poll_ms"] = poll
        if v["phase"] in ("ready",):
            v["message"] = self.cfg.utterances["screen"]["waiting"]
        if v["phase"] in ("aborted", "error"):
            v["message"] = self.cfg.utterances["screen"]["waiting"]
        return v


# ---------------------------------------------------------------------------- Flask app
def create_app(manager: GameManager) -> Flask:
    app = Flask(__name__, static_folder=None)
    app.config["manager"] = manager
    m = manager

    def ok(**kw):
        return jsonify(dict(ok=True, **kw))

    def fail(msg: str, code: int = 400):
        return jsonify(ok=False, error=msg), code

    def body() -> Dict[str, Any]:
        return request.get_json(silent=True) or {}

    def panel_log(action: str, **fields):
        s = m.session
        if s is not None and not s.finished:
            s.log("panel_action", action=action, **fields)
        else:
            m.events.write("panel_action", action=action, **fields)

    # ---------------- pages
    @app.get("/")
    def participant_page():
        return send_from_directory(WEB_DIR, "participant.html")

    @app.get("/experimenter")
    def experimenter_page():
        return send_from_directory(WEB_DIR, "experimenter.html")

    @app.get("/calibration")
    def calibration_page():
        return send_from_directory(WEB_DIR, "calibration.html")

    @app.get("/web/<path:name>")
    def web_static(name):
        resp = send_from_directory(WEB_DIR, name)
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/eyes/<path:name>")
    def eyes_static(name):
        return send_from_directory(EYES_DIR, name)

    @app.after_request
    def no_cache(resp):
        if request.path.startswith("/api/"):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    # ---------------- participant API
    @app.get("/api/state")
    def api_state():
        return jsonify(m.participant_state())

    @app.post("/api/tap")
    def api_tap():
        b = body()
        s = m.session
        if s is None:
            return jsonify(accepted=False, reason="no_session")
        return jsonify(s.submit_tap(b.get("session_id"), b.get("round"), b.get("card"),
                                    b.get("client_decision_ms")))

    # ---------------- experimenter API
    @app.get("/api/exp/state")
    def exp_state():
        return jsonify(m.experimenter_state())

    @app.post("/api/exp/lookup")
    def exp_lookup():
        b = body()
        try:
            return ok(**m.lookup(b.get("participant_id", ""), b.get("test_condition")))
        except AllocationError as e:
            return fail(str(e))

    @app.post("/api/exp/register_replacement")
    def exp_register():
        b = body()
        try:
            info = m.register_replacement(b.get("participant_id", ""), b.get("replaces", ""))
            return ok(**info)
        except AllocationError as e:
            return fail(str(e))

    @app.post("/api/exp/start")
    def exp_start():
        b = body()
        try:
            s = m.start(b.get("participant_id", ""), rerun=bool(b.get("rerun")),
                        test_condition=b.get("test_condition"))
        except (AllocationError, LogExistsError, RuntimeError) as e:
            return fail(str(e), 409 if not isinstance(e, AllocationError) else 400)
        panel_log("start_session", rerun=bool(b.get("rerun")))
        return ok(session_id=s.session_id, csv=str(s.csv.path), condition=s.condition)

    def _session_or_fail():
        s = m.session
        if s is None or s.finished:
            return None
        return s

    @app.post("/api/exp/pause")
    def exp_pause():
        s = _session_or_fail()
        if not s:
            return fail("no running session", 409)
        return ok(changed=s.pause())

    @app.post("/api/exp/resume")
    def exp_resume():
        s = _session_or_fail()
        if not s:
            return fail("no running session", 409)
        return ok(changed=s.resume())

    @app.post("/api/exp/repeat")
    def exp_repeat():
        s = _session_or_fail()
        if not s:
            return fail("no running session", 409)
        f = s.repeat_last()
        return ok(file=f) if f else fail("nothing to repeat yet", 409)

    @app.post("/api/exp/skip")
    def exp_skip():
        s = _session_or_fail()
        if not s:
            return fail("no running session", 409)
        s.skip()
        return ok()

    @app.post("/api/exp/anomaly")
    def exp_anomaly():
        note = body().get("note", "")
        s = m.session
        if s is not None and not s.finished:
            s.mark_anomaly(note)
        else:
            m.events.write("anomaly", source="experimenter", note=note,
                           participant_id=s.pid if s else None,
                           session_id=s.session_id if s else None)
        return ok()

    @app.post("/api/exp/end")
    def exp_end():
        s = _session_or_fail()
        if not s:
            return fail("no running session", 409)
        panel_log("end_session")
        s.abort("ended_by_experimenter")
        s.join(timeout=5)
        return ok(phase=s.phase.value)

    @app.post("/api/exp/reset")
    def exp_reset():
        try:
            m.reset()
        except RuntimeError as e:
            return fail(str(e), 409)
        return ok()

    # ---------------- calibration API
    def _cal_guard():
        if not m.calibration_allowed():
            return fail("calibration only when no session is running (or the session is paused)", 409)
        return None

    @app.get("/api/cal/state")
    def cal_state():
        r = m.cfg.robot
        return jsonify(poses=r["poses"], limits=m.robot.limits, nod=r.get("nod"), motion=r.get("motion"),
                       volume=r.get("volume"), eyes=r["eyes"], robot=m.robot.summary(),
                       sounds=m.required_sounds(), allowed=m.calibration_allowed())

    @app.post("/api/cal/move")
    def cal_move():
        g = _cal_guard()
        if g:
            return g
        b = body()
        try:
            pan, tilt = m.robot.clamp_pose(float(b["pan"]), float(b["tilt"]))
        except (KeyError, TypeError, ValueError):
            return fail("pan and tilt (numbers) required")
        m.robot.move(pan, tilt)
        return ok(pan=pan, tilt=tilt)

    @app.post("/api/cal/save_pose")
    def cal_save_pose():
        g = _cal_guard()
        if g:
            return g
        b = body()
        target = b.get("target")
        if target not in m.cfg.robot["poses"]:
            return fail(f"unknown target {target}")
        try:
            pan, tilt = m.robot.clamp_pose(float(b["pan"]), float(b["tilt"]))
        except (KeyError, TypeError, ValueError):
            return fail("pan and tilt (numbers) required")
        m.cfg.robot["poses"][target] = {"pan": pan, "tilt": tilt}
        m.cfg.save_robot()
        panel_log("calibration_save_pose", target=target, pan=pan, tilt=tilt)
        return ok(target=target, pan=pan, tilt=tilt)

    @app.post("/api/cal/save_settings")
    def cal_save_settings():
        g = _cal_guard()
        if g:
            return g
        b = body()
        r = m.cfg.robot
        try:
            if "volume" in b:
                r["volume"] = int(max(0, min(100, int(b["volume"]))))
            if "nod_tilt_delta" in b:
                r.setdefault("nod", {})["tilt_delta"] = float(max(-12, min(12, float(b["nod_tilt_delta"]))))
            if "nod_hold_s" in b:
                r.setdefault("nod", {})["hold_s"] = float(max(0.3, min(3.0, float(b["nod_hold_s"]))))
            if "settle_s" in b:
                r.setdefault("motion", {})["settle_s"] = float(max(0.0, min(4.0, float(b["settle_s"]))))
        except (TypeError, ValueError):
            return fail("invalid number")
        m.cfg.save_robot()
        panel_log("calibration_save_settings", **{k: b[k] for k in b})
        return ok(volume=r.get("volume"), nod=r.get("nod"), motion=r.get("motion"))

    @app.post("/api/cal/look")
    def cal_look():
        g = _cal_guard()
        if g:
            return g
        target = body().get("target")
        if target not in m.cfg.robot["poses"]:
            return fail(f"unknown target {target}")
        m.robot.look_at(target, settle=False)
        return ok()

    @app.post("/api/cal/nod")
    def cal_nod():
        g = _cal_guard()
        if g:
            return g
        m.robot.nod()
        return ok()

    @app.post("/api/cal/prepare")
    def cal_prepare():
        g = _cal_guard()
        if g:
            return g
        m.robot.prepare()
        panel_log("calibration_prepare")
        return ok()

    @app.post("/api/cal/sound")
    def cal_sound():
        g = _cal_guard()
        if g:
            return g
        name = body().get("name")
        if name not in m.required_sounds():
            return fail("unknown sound")
        m.robot.play(name)
        return ok()

    @app.post("/api/cal/eyes")
    def cal_eyes():
        g = _cal_guard()
        if g:
            return g
        name = body().get("name")
        allowed = set(m.required_images()) | {p.name for p in EYES_DIR.glob("cg_eyes_*.gif")}
        if name not in allowed:
            return fail("unknown eye image")
        m.robot.eyes(name)
        return ok()

    @app.post("/api/cal/volume")
    def cal_volume():
        g = _cal_guard()
        if g:
            return g
        try:
            v = int(body().get("volume"))
        except (TypeError, ValueError):
            return fail("volume 0-100 required")
        m.robot.set_volume(v)
        return ok(volume=v)

    return app
