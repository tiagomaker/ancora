"""Compact UTF-8 JSON for events, SSE frames and webhook bodies."""

from __future__ import annotations

from typing import Any

from pydantic_core import to_json


def dumps(value: Any) -> bytes:
    """NaN and infinity become null: they are not JSON, and a browser would drop the whole event."""
    return to_json(value, fallback=str, inf_nan_mode="null")
