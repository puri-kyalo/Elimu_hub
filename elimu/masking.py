"""Pure helpers (no Django imports) that mask sensitive learner/applicant fields (KDPA 2019)."""
from __future__ import annotations

import datetime as dt

BULLET = "•"


def mask_phone(value: str | None) -> str:
    v = (value or "").strip()
    if len(v) < 7:
        return BULLET * len(v)
    return v[:5] + BULLET * (len(v) - 8) + v[-3:]


def mask_upi(value: str | None) -> str:
    v = (value or "").strip()
    if len(v) <= 4:
        return BULLET * len(v)
    return v[:2] + BULLET * (len(v) - 4) + v[-2:]


def mask_dob(value: dt.date | str | None) -> str:
    if not value:
        return ""
    year = value.year if isinstance(value, dt.date) else str(value)[:4]
    return f"{year}-{BULLET * 2}-{BULLET * 2}"


def mask_sha256(value: str | None) -> str:
    v = (value or "").strip()
    return (v[:8] + "…") if v else ""


def mask_name(value: str | None) -> str:
    """'Wanjiru Kamau' -> 'Wanjiru K.' (used on live e-Clash leaderboards)."""
    parts = (value or "").split()
    if not parts:
        return "Player"
    return parts[0] if len(parts) == 1 else f"{parts[0]} {parts[-1][0]}."
