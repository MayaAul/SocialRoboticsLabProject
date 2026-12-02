"""Loading and saving of the JSON configuration files in ``config/``."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Optional

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
ASSETS_DIR = ROOT / "assets"
SOUNDS_DIR = ASSETS_DIR / "sounds"
EYES_DIR = ASSETS_DIR / "eyes"
WEB_DIR = ROOT / "web"


def load_json(path: Path) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json_atomic(path: Path, data: Dict[str, Any], backup: bool = True) -> None:
    """Write JSON via a temp file + rename; keep ``<name>.bak`` of the old file."""
    path = Path(path)
    if backup and path.exists():
        shutil.copy2(path, path.with_suffix(path.suffix + ".bak"))
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)


def file_sha256(path: Path, length: int = 12) -> str:
    h = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    return h[:length]


@dataclass
class AppConfig:
    """All configuration of one server run."""

    config_dir: Path = CONFIG_DIR
    sounds_dir: Path = SOUNDS_DIR
    log_dir: Optional[Path] = None
    game: Dict[str, Any] = field(default_factory=dict)
    robot: Dict[str, Any] = field(default_factory=dict)
    sequence: Dict[str, Any] = field(default_factory=dict)
    allocation: Dict[str, Any] = field(default_factory=dict)
    utterances: Dict[str, Any] = field(default_factory=dict)
    durations: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def load(cls, config_dir: Path = CONFIG_DIR, sounds_dir: Path = SOUNDS_DIR,
             log_dir: Optional[Path] = None) -> "AppConfig":
        config_dir = Path(config_dir)
        cfg = cls(config_dir=config_dir, sounds_dir=Path(sounds_dir))
        cfg.game = load_json(config_dir / "game.json")
        cfg.robot = load_json(config_dir / "robot.json")
        cfg.sequence = load_json(config_dir / "sequence.json")
        cfg.allocation = load_json(config_dir / "allocation.json")
        cfg.utterances = load_json(config_dir / "utterances.json")
        dur_path = Path(sounds_dir) / "durations.json"
        cfg.durations = load_json(dur_path) if dur_path.exists() else {}
        if log_dir is None:
            log_dir = Path(cfg.game.get("log_dir", "logs"))
            if not log_dir.is_absolute():
                log_dir = ROOT / log_dir
        cfg.log_dir = Path(log_dir)
        return cfg

    # ------------------------------------------------------------ helpers
    @property
    def rounds(self):
        return self.sequence["rounds"]

    def sequence_fingerprint(self) -> str:
        return file_sha256(self.config_dir / "sequence.json")

    def save_robot(self) -> None:
        save_json_atomic(self.config_dir / "robot.json", self.robot)

    def save_allocation(self) -> None:
        save_json_atomic(self.config_dir / "allocation.json", self.allocation)
