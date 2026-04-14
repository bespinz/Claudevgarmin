"""Shared parsing helpers."""
from __future__ import annotations


def parse_time_to_seconds(text: str) -> int:
    """Parse HH:MM:SS or MM:SS or raw seconds into integer seconds.

    >>> parse_time_to_seconds("2:59:30")
    10770
    >>> parse_time_to_seconds("42:15")
    2535
    >>> parse_time_to_seconds("90")
    90
    """
    text = text.strip()
    if ":" not in text:
        return int(text)
    parts = [int(p) for p in text.split(":")]
    if len(parts) == 2:
        m, s = parts
        return m * 60 + s
    if len(parts) == 3:
        h, m, s = parts
        return h * 3600 + m * 60 + s
    raise ValueError(f"unrecognised time string: {text!r}")


def format_seconds(seconds: float) -> str:
    """Format seconds → H:MM:SS or M:SS."""
    seconds = int(round(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"
