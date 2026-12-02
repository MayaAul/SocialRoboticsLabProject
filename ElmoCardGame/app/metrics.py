"""Per-round outcome measures (compliance, correctness, decision time)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass
class RoundOutcome:
    robot_correct: bool
    followed_robot: bool
    participant_correct: bool


def round_outcome(heart: int, suggestion: int, chosen: int) -> RoundOutcome:
    return RoundOutcome(
        robot_correct=(heart == suggestion),
        followed_robot=(chosen == suggestion),
        participant_correct=(chosen == heart),
    )


def decision_time_ms(unlock_monotonic: float, tap_monotonic: float) -> int:
    """Server-side decision time in ms (unlock -> tap received). Never negative."""
    return max(0, int(round((tap_monotonic - unlock_monotonic) * 1000)))


def sanitize_client_ms(value: object, server_ms: int, tolerance_ms: int = 2000) -> Optional[int]:
    """Client-measured decision time (cards visibly unlocked -> touch).

    Accepted only if it is a plausible number: non-negative and not much larger than the
    server-side value (the client can only see the unlock *after* the server unlocked).
    """
    try:
        v = int(round(float(value)))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if v < 0 or v > server_ms + tolerance_ms:
        return None
    return v
