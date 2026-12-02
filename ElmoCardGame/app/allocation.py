"""Participant-ID -> condition lookup (allocation list + replacement IDs)."""
from __future__ import annotations

import re
from typing import Dict, Optional, Tuple

PID_RE = re.compile(r"^P\d{2,3}$")
TEST_RE = re.compile(r"^TEST[-_A-Z0-9]*$")
CONDITION_NAMES = {1: "assertive", 2: "suggestive"}


class AllocationError(ValueError):
    pass


def normalize_pid(pid: str) -> str:
    pid = (pid or "").strip().upper()
    m = re.match(r"^P(\d{1,3})$", pid)
    if m:
        pid = f"P{int(m.group(1)):02d}"
    return pid


def is_test_id(pid: str) -> bool:
    return bool(TEST_RE.match(normalize_pid(pid)))


def lookup_condition(pid: str, allocation: Dict) -> Tuple[int, str]:
    """Return (condition, explanation). Raises AllocationError if unknown.

    Regular IDs come from ``allocation``; replacement IDs (P21+) from ``replacements``
    (mapping new ID -> voided ID, resolved recursively).
    """
    pid = normalize_pid(pid)
    if not PID_RE.match(pid):
        raise AllocationError(f"'{pid}' is not a valid participant ID (expected e.g. P07)")
    alloc = allocation.get("allocation", {})
    repl = allocation.get("replacements", {})
    seen = []
    cur = pid
    while True:
        if cur in alloc:
            cond = int(alloc[cur])
            how = "allocation list" if cur == pid else f"replaces {' -> '.join(seen[1:] + [cur])}"
            return cond, how
        if cur in repl and repl[cur]:
            seen.append(cur)
            cur = normalize_pid(repl[cur])
            if cur in seen:
                raise AllocationError(f"replacement cycle for {pid}")
            continue
        if cur == pid:
            raise AllocationError(
                f"{pid} is not in the allocation list. Replacement IDs (P21+) must first be "
                f"registered with the ID they replace.")
        raise AllocationError(f"{pid} replaces {cur}, which is unknown")


def register_replacement(new_pid: str, voided_pid: str, allocation: Dict) -> int:
    """Add ``new_pid`` as replacement of ``voided_pid``; returns its condition."""
    new_pid, voided_pid = normalize_pid(new_pid), normalize_pid(voided_pid)
    if not PID_RE.match(new_pid):
        raise AllocationError(f"invalid replacement ID {new_pid}")
    if new_pid in allocation.get("allocation", {}):
        raise AllocationError(f"{new_pid} is a regular ID, not a replacement ID")
    repl = allocation.setdefault("replacements", {})
    if new_pid in repl and normalize_pid(repl[new_pid]) != voided_pid:
        raise AllocationError(f"{new_pid} already replaces {repl[new_pid]}")
    for other, target in repl.items():
        if other != new_pid and normalize_pid(target) == voided_pid:
            raise AllocationError(f"{voided_pid} is already replaced by {other}")
    cond, _ = lookup_condition(voided_pid, allocation)
    repl[new_pid] = voided_pid
    return cond


def condition_name(cond: int) -> str:
    return CONDITION_NAMES[int(cond)]


def parse_test_condition(value: Optional[object]) -> int:
    try:
        c = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise AllocationError("choose condition 1 or 2 for a TEST session")
    if c not in (1, 2):
        raise AllocationError("condition must be 1 or 2")
    return c
