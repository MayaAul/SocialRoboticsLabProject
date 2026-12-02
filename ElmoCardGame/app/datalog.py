"""Logging: one CSV per participant (one row per round) + an append-only JSONL event log.

* Pseudonymous IDs only (P01 ... / TEST...). Never write names.
* Participant files are created with mode 'x' (exclusive): an existing file is NEVER
  overwritten. A re-run must be requested explicitly and gets a suffix (_run2, _run3...).
* Every write is flushed and fsync'ed so a crash loses at most the current round.
"""
from __future__ import annotations

import csv
import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

CSV_COLUMNS = [
    "participant_id", "condition", "condition_name", "session_id", "round",
    "heart_pos", "suggested_card", "robot_correct", "chosen_card", "followed_robot",
    "participant_correct", "after_robot_error", "unlock_ts", "tap_ts",
    "decision_time_ms", "decision_time_client_ms", "score_after",
    "repeats", "pauses", "skips", "robot_errors", "ignored_taps", "anomaly", "anomaly_notes",
    "sequence_version", "app_version",
]


def iso_now(ts: Optional[float] = None) -> str:
    dt = datetime.fromtimestamp(ts, tz=timezone.utc) if ts is not None else datetime.now(timezone.utc)
    return dt.astimezone().isoformat(timespec="milliseconds")


class LogExistsError(FileExistsError):
    pass


class EventLog:
    """Append-only JSON-lines log shared by all sessions (thread-safe)."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def write(self, event: str, **fields: Any) -> Dict[str, Any]:
        rec = {"ts": iso_now(), "event": event}
        rec.update(fields)
        line = json.dumps(rec, ensure_ascii=False, default=str)
        with self._lock:
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
                f.flush()
                os.fsync(f.fileno())
        return rec


def participant_csv_path(log_dir: Path, pid: str, is_test: bool) -> Path:
    if is_test:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        return Path(log_dir) / "test" / f"{pid}_{stamp}.csv"
    return Path(log_dir) / "participants" / f"{pid}.csv"


def existing_participant_files(log_dir: Path, pid: str):
    d = Path(log_dir) / "participants"
    if not d.exists():
        return []
    return sorted(p for p in d.glob(f"{pid}*.csv")
                  if p.stem == pid or p.stem.startswith(pid + "_run"))


def next_free_path(path: Path) -> Path:
    """P01.csv -> P01_run2.csv -> P01_run3.csv ..."""
    if not path.exists():
        return path
    k = 2
    while True:
        cand = path.with_name(f"{path.stem}_run{k}{path.suffix}")
        if not cand.exists():
            return cand
        k += 1


class ParticipantCSV:
    """One CSV per participant session. Refuses to overwrite."""

    def __init__(self, path: Path, allow_suffix: bool = False):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            if not allow_suffix:
                raise LogExistsError(f"log file already exists: {path}")
            path = next_free_path(path)
        self.path = path
        self._lock = threading.Lock()
        # 'x' = exclusive creation: fails instead of overwriting (also guards races)
        with open(self.path, "x", newline="", encoding="utf-8") as f:
            csv.DictWriter(f, fieldnames=CSV_COLUMNS).writeheader()
            f.flush()
            os.fsync(f.fileno())

    def write_row(self, row: Dict[str, Any]) -> None:
        clean = {k: _fmt(row.get(k, "")) for k in CSV_COLUMNS}
        with self._lock:
            with open(self.path, "a", newline="", encoding="utf-8") as f:
                csv.DictWriter(f, fieldnames=CSV_COLUMNS).writerow(clean)
                f.flush()
                os.fsync(f.fileno())


def _fmt(v: Any) -> Any:
    if isinstance(v, bool):
        return int(v)
    if v is None:
        return ""
    return v
