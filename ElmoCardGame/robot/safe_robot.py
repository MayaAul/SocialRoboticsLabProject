"""Safe, non-blocking control of ELMO for the card game.

* ``TimeoutElmoAPI`` subclasses the vendored ``ElmoV2API`` and adds request timeouts,
  raises ``RobotError`` on any failure (HTTP error, timeout, ``success: false``).
* ``RobotController`` runs every robot command in ONE background worker thread
  (commands are serialised, web requests are never blocked), clamps all angles,
  interpolates head motions in small steps, and reports errors through a callback
  instead of raising -- a robot failure must never crash the game.

Firmware notes (idmind-robotics/elmo-v2, HEAD, 2026-12):
  * firmware clamps pan to [-40, 40] deg and tilt to [-15, 15] deg;
  * the pan/tilt driver loop applies a new target only about once per second and the
    servos interpolate themselves (playtime ~1-2 s) -> keep holds >= ~1 s (e.g. nod);
  * touch "blush" behaviour shows love.png and plays love.wav when the head is touched,
    "look_around" moves the head on its own -> both are disabled at session start.
"""
from __future__ import annotations

import concurrent.futures as cf
import math
import threading
import time
from typing import Any, Callable, Dict, List, Optional

import requests

from .ElmoV2API import ElmoV2API


class RobotError(RuntimeError):
    pass


class TimeoutElmoAPI(ElmoV2API):
    """ElmoV2API with timeouts and proper error reporting."""

    def __init__(self, robot_ip: str, port: int = 8001, timeout_s: float = 2.0, debug: bool = False):
        super().__init__(robot_ip, debug=debug)
        if port != self.PORT:  # the original class hard-codes 8001
            base = f"http://{robot_ip}:{port}/"
            self.REQUEST_PATH = base
            self.GET_REQUEST_PATH = base + "status"
            self.POST_COMMAND_PATH = base + "command"
        self.timeout_s = timeout_s
        self._session = requests.Session()

    def status(self) -> Dict[str, Any]:  # type: ignore[override]
        try:
            r = self._session.get(self.GET_REQUEST_PATH, timeout=self.timeout_s)
            r.raise_for_status()
            return r.json()
        except (requests.RequestException, ValueError) as e:
            raise RobotError(f"status failed: {e}") from e

    def post_command(self, command: Dict[str, Any]) -> Dict[str, Any]:  # type: ignore[override]
        try:
            r = self._session.post(self.POST_COMMAND_PATH, json=command, timeout=self.timeout_s)
            r.raise_for_status()
            data = r.json()
        except (requests.RequestException, ValueError) as e:
            raise RobotError(f"{command.get('op')} failed: {e}") from e
        if isinstance(data, dict) and data.get("success") is False:
            raise RobotError(f"{command.get('op')} rejected by robot: {data.get('message')}")
        return data


def clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


class RobotController:
    """High-level, thread-safe robot actions used by the game and the calibration page."""

    def __init__(self, api: ElmoV2API, robot_cfg: Dict[str, Any],
                 on_event: Optional[Callable[..., None]] = None,
                 time_scale: float = 1.0, status_api: Optional[ElmoV2API] = None,
                 mode: str = "real"):
        self.api = api
        self.status_api = status_api or api
        self.cfg = robot_cfg
        self.on_event = on_event or (lambda *a, **k: None)
        self.time_scale = time_scale
        self.mode = mode
        self._exec = cf.ThreadPoolExecutor(max_workers=1, thread_name_prefix="robot")
        self._lock = threading.Lock()
        self.pan: Optional[float] = None    # last commanded angles
        self.tilt: Optional[float] = None
        self.error_count = 0
        self.last_error: Optional[str] = None
        self.status: Dict[str, Any] = {}
        self.connected: Optional[bool] = None
        self.last_status_ts: Optional[float] = None
        self._poll_stop = threading.Event()
        self._poll_thread: Optional[threading.Thread] = None

    # ------------------------------------------------------------------ infra
    def _sleep(self, s: float) -> None:
        if s > 0:
            time.sleep(s * self.time_scale)

    def _call(self, fn: Callable, *args, what: str = "") -> bool:
        """Run one API call; log and swallow every error."""
        try:
            fn(*args)
            return True
        except Exception as e:  # noqa: BLE001 - robot errors must never propagate
            with self._lock:
                self.error_count += 1
                self.last_error = f"{what or getattr(fn, '__name__', 'call')}: {e}"
            self.on_event("robot_error", action=what or getattr(fn, "__name__", "call"), error=str(e))
            return False

    def submit(self, fn: Callable[[], bool], label: str) -> "cf.Future[bool]":
        def run() -> bool:
            try:
                return bool(fn())
            except Exception as e:  # noqa: BLE001
                self.on_event("robot_error", action=label, error=repr(e))
                return False
        return self._exec.submit(run)

    def shutdown(self) -> None:
        self._poll_stop.set()
        self._exec.shutdown(wait=False, cancel_futures=True)

    # ------------------------------------------------------------------ limits
    @property
    def limits(self) -> Dict[str, float]:
        lim = self.cfg.get("limits", {})
        return {
            "pan_min": max(-40.0, float(lim.get("pan_min", -35))),
            "pan_max": min(40.0, float(lim.get("pan_max", 35))),
            "tilt_min": max(-15.0, float(lim.get("tilt_min", -12))),
            "tilt_max": min(15.0, float(lim.get("tilt_max", 12))),
        }

    def clamp_pose(self, pan: float, tilt: float):
        lim = self.limits
        return (round(clamp(float(pan), lim["pan_min"], lim["pan_max"]), 1),
                round(clamp(float(tilt), lim["tilt_min"], lim["tilt_max"]), 1))

    # ------------------------------------------------------------------ motion (worker side)
    def _move_to(self, pan: float, tilt: float, force: bool = False) -> bool:
        pan, tilt = self.clamp_pose(pan, tilt)
        motion = self.cfg.get("motion", {})
        step = max(0.5, float(motion.get("max_step_deg", 5)))
        delay = float(motion.get("step_delay_s", 0.15))
        p0 = self.pan if self.pan is not None else pan
        t0 = self.tilt if self.tilt is not None else tilt
        n = max(1, int(math.ceil(max(abs(pan - p0), abs(tilt - t0)) / step)))
        ok = True
        for i in range(1, n + 1):
            p = round(p0 + (pan - p0) * i / n, 1)
            t = round(t0 + (tilt - t0) * i / n, 1)
            if p != self.pan or self.pan is None:
                ok &= self._call(self.api.set_pan, p, what="set_pan")
                self.pan = p
            if t != self.tilt or self.tilt is None:
                ok &= self._call(self.api.set_tilt, t, what="set_tilt")
                self.tilt = t
            if i < n:
                self._sleep(delay)
        if force:  # re-send the final target even if we believe the head is already there
            ok &= self._call(self.api.set_pan, pan, what="set_pan")
            ok &= self._call(self.api.set_tilt, tilt, what="set_tilt")
            self.pan, self.tilt = pan, tilt
        return ok

    # ------------------------------------------------------------------ public actions (non-blocking)
    def prepare(self, volume: Optional[int] = None) -> "cf.Future[bool]":
        """Torque on, disable autonomous behaviours, set volume, idle eyes, face participant."""
        def run() -> bool:
            ok = True
            for b in self.cfg.get("disable_behaviours_on_start", []):
                ok &= self._call(self.api.enable_behavior, b, False, what=f"disable_{b}")
            ok &= self._call(self.api.set_pan_torque, True, what="set_pan_torque")
            ok &= self._call(self.api.set_tilt_torque, True, what="set_tilt_torque")
            vol = self.cfg.get("volume") if volume is None else volume
            if vol is not None:
                ok &= self._call(self.api.set_volume, int(vol), what="set_volume")
            ok &= self._call(self.api.set_screen, self.cfg["eyes"]["idle"], what="set_screen")
            if self.pan is None:
                st = self.status or {}
                if isinstance(st.get("pan"), (int, float)) and isinstance(st.get("tilt"), (int, float)):
                    self.pan, self.tilt = float(st["pan"]), float(st["tilt"])
            pose = self.cfg["poses"]["participant"]
            ok &= self._move_to(pose["pan"], pose["tilt"], force=True)
            return ok
        return self.submit(run, "prepare")

    def look_at(self, target: str, settle: bool = True) -> "cf.Future[bool]":
        """target: 'participant', 'card1', 'card2', 'card3'."""
        def run() -> bool:
            pose = self.cfg["poses"][target]
            ok = self._move_to(pose["pan"], pose["tilt"])
            if settle:
                self._sleep(float(self.cfg.get("motion", {}).get("settle_s", 1.0)))
            return ok
        return self.submit(run, f"look_at_{target}")

    def move(self, pan: float, tilt: float) -> "cf.Future[bool]":
        return self.submit(lambda: self._move_to(pan, tilt), "move")

    def nod(self) -> "cf.Future[bool]":
        """Short nod: tilt down by tilt_delta, hold, back up. Identical in both conditions."""
        def run() -> bool:
            nod = self.cfg.get("nod", {})
            base_p = self.pan if self.pan is not None else self.cfg["poses"]["participant"]["pan"]
            base_t = self.tilt if self.tilt is not None else self.cfg["poses"]["participant"]["tilt"]
            ok = True
            for _ in range(max(1, int(nod.get("repeat", 1)))):
                ok &= self._move_to(base_p, base_t + float(nod.get("tilt_delta", -8)))
                self._sleep(float(nod.get("hold_s", 1.0)))
                ok &= self._move_to(base_p, base_t)
                self._sleep(float(nod.get("hold_s", 1.0)))
            return ok
        return self.submit(run, "nod")

    def play(self, sound_file: str) -> "cf.Future[bool]":
        return self.submit(lambda: self._call(self.api.play_sound, sound_file, what="play_sound"),
                           f"play {sound_file}")

    def eyes(self, image_file: str) -> "cf.Future[bool]":
        return self.submit(lambda: self._call(self.api.set_screen, image_file, what="set_screen"),
                           f"eyes {image_file}")

    def set_volume(self, volume: int) -> "cf.Future[bool]":
        v = int(clamp(int(volume), 0, 100))
        return self.submit(lambda: self._call(self.api.set_volume, v, what="set_volume"), "set_volume")

    def torque(self, on: bool) -> "cf.Future[bool]":
        def run() -> bool:
            return (self._call(self.api.set_pan_torque, bool(on), what="set_pan_torque")
                    & self._call(self.api.set_tilt_torque, bool(on), what="set_tilt_torque"))
        return self.submit(run, "torque")

    # ------------------------------------------------------------------ status polling
    def poll_status_once(self) -> bool:
        try:
            st = self.status_api.status()
            ok = isinstance(st, dict)
        except Exception as e:  # noqa: BLE001
            st, ok = None, False
            with self._lock:
                self.last_error = f"status: {e}"
        with self._lock:
            was = self.connected
            self.connected = ok
            if ok:
                self.status = st or {}
                self.last_status_ts = time.time()
        if was is not None and was != ok:
            self.on_event("robot_connection", connected=ok, error=None if ok else self.last_error)
        return ok

    def start_polling(self, interval_s: float) -> None:
        def loop():
            while not self._poll_stop.is_set():
                self.poll_status_once()
                self._poll_stop.wait(interval_s)
        self._poll_thread = threading.Thread(target=loop, name="robot-status", daemon=True)
        self._poll_thread.start()

    def summary(self, required_sounds: List[str] = (), required_images: List[str] = ()) -> Dict[str, Any]:
        with self._lock:
            st = dict(self.status)
            out = {
                "mode": self.mode,
                "connected": self.connected,
                "last_status_ts": self.last_status_ts,
                "error_count": self.error_count,
                "last_error": self.last_error,
                "battery_percentage": st.get("battery_percentage"),
                "volume": st.get("volume"),
                "pan": st.get("pan"), "tilt": st.get("tilt"),
                "pan_torque": st.get("pan_torque"), "tilt_torque": st.get("tilt_torque"),
                "behaviour_look_around": st.get("behaviour_look_around"),
                "behaviour_blush": st.get("behaviour_blush"),
                "commanded_pan": self.pan, "commanded_tilt": self.tilt,
            }
        out["missing_sounds"] = _missing(required_sounds, st.get("sound_list"))
        out["missing_images"] = _missing(required_images, st.get("image_list"))
        return out


def _missing(required, available) -> Optional[List[str]]:
    """Which required files are not listed by the robot (None = robot list unknown)."""
    if not isinstance(available, list):
        return None
    names = " ".join(str(a) for a in available)
    return [r for r in required if r not in names]
