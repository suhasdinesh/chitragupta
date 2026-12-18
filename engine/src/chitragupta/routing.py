"""Decides which STT engine processes a meeting."""

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class Route:
    engine: Literal["local", "sarvam"]
    diarize: bool
    reason: str


def choose_engine(mode: str, privacy: str, spent: float, budget: float, estimated: float) -> Route:
    """Critical + cloud-ok + within the monthly budget → Sarvam; everything else → local."""
    if mode != "critical":
        return Route("local", False, f"{mode} mode")
    if privacy == "local-only":
        return Route("local", False, "project is local-only")
    if spent + estimated > budget:
        return Route("local", False, f"monthly budget ₹{budget:.0f} would be exceeded (spent ₹{spent:.2f})")
    return Route("sarvam", True, "critical mode")
