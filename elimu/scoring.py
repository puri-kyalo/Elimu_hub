"""Pure e-Clash scoring. Inputs come only from server state (DB question + server timestamps)."""
from __future__ import annotations

MAX_POINTS = 1000
MIN_CORRECT_POINTS = 500
DECAY_PER_SECOND = 35
GRACE_SECONDS = 0.75  # network latency allowance; anything later is rejected as TIME_UP


def compute_points(elapsed_seconds: float, time_limit_seconds: float, correct: bool) -> int:
    if not correct:
        return 0
    if elapsed_seconds > time_limit_seconds + GRACE_SECONDS:
        return 0
    elapsed = max(0.1, elapsed_seconds)
    return max(MIN_CORRECT_POINTS, int(MAX_POINTS - elapsed * DECAY_PER_SECOND))


def is_late(elapsed_seconds: float, time_limit_seconds: float) -> bool:
    return elapsed_seconds > time_limit_seconds + GRACE_SECONDS
