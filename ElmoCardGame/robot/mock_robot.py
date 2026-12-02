"""Mock ELMO for testing at home (``python run.py --mock``).

Implements the same interface as the vendored ``ElmoV2API`` (subclass; only
``post_command`` and ``status`` are replaced). Commands are recorded/printed and,
optionally, sounds are played on the laptop speakers.
"""
from __future__ import annotations

import platform
import random
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from .ElmoV2API import ElmoV2API
from .safe_robot import RobotError


class MockElmoAPI(ElmoV2API):
    def __init__(self, sounds_dir: Optional[Path] = None, play_audio: bool = False,
                 verbose: bool = True, fail_rate: float = 0.0, latency_s: float = 0.0,
                 seed: Optional[int] = None):
        super().__init__("mock-elmo")
        self.sounds_dir = Path(sounds_dir) if sounds_dir else None
        self.play_audio_locally = play_audio
        self.verbose = verbose
        self.fail_rate = fail_rate
        self.latency_s = latency_s
        self.commands: List[Dict[str, Any]] = []
        self._rng = random.Random(seed)
        self._lock = threading.Lock()
        self.state = {"pan": 0.0, "tilt": 0.0, "volume": 70, "pan_torque": False,
                      "tilt_torque": False, "behaviour_look_around": True, "behaviour_blush": True}

    # -- the only two methods the real class uses for I/O
    def status(self) -> Dict[str, Any]:  # type: ignore[override]
        with self._lock:
            st = dict(self.state)
        st.update({"battery_percentage": 100, "mock": True})
        return st

    def post_command(self, command: Dict[str, Any]) -> Dict[str, Any]:  # type: ignore[override]
        if self.latency_s:
            time.sleep(self.latency_s)
        with self._lock:
            self.commands.append(dict(command, _t=time.monotonic()))
        if self.verbose:
            print(f"[MOCK ELMO] {command}", flush=True)
        if self.fail_rate and self._rng.random() < self.fail_rate:
            raise RobotError(f"{command.get('op')} failed: simulated mock failure")
        op = command.get("op")
        with self._lock:
            if op == "set_pan":
                self.state["pan"] = command["angle"]
            elif op == "set_tilt":
                self.state["tilt"] = command["angle"]
            elif op == "set_volume":
                self.state["volume"] = command["volume"]
            elif op == "set_pan_torque":
                self.state["pan_torque"] = bool(command["control"])
            elif op == "set_tilt_torque":
                self.state["tilt_torque"] = bool(command["control"])
            elif op == "enable_behaviour":
                self.state[f"behaviour_{command['name']}"] = bool(command["control"])
        if op == "play_sound" and self.play_audio_locally:
            play_local(self.sounds_dir / command["name"] if self.sounds_dir else Path(command["name"]))
        return {"success": True, "message": "OK (mock)"}

    def ops(self, name: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock:
            return [c for c in self.commands if name is None or c.get("op") == name]


def play_local(path: Path) -> None:
    """Play a WAV file asynchronously on the laptop (best effort, never raises)."""
    if not path.exists():
        print(f"[MOCK ELMO] sound file not found locally: {path}", flush=True)
        return
    try:
        system = platform.system()
        if system == "Windows":
            import winsound  # type: ignore
            winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC)
            return
        for cmd in (["afplay"], ["paplay"], ["aplay", "-q"], ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet"]):
            if shutil.which(cmd[0]):
                subprocess.Popen(cmd + [str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return
        print("[MOCK ELMO] no audio player found (afplay/paplay/aplay/ffplay)", flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"[MOCK ELMO] could not play {path}: {e}", flush=True)
