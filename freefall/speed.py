"""Speed presets: Default, Fast, Fastest.

Speed comes from four levers: how much the model thinks (effort), whether the
provider's low-latency mode is used, how big each screenshot is, and how long
we wait for the UI to settle after acting.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SpeedProfile:
    name: str
    label: str
    effort: str  # Claude output_config.effort
    openai_effort: str  # OpenAI reasoning.effort
    fast_mode: bool  # Claude `speed: "fast"` where available
    max_visual_tokens: int  # screenshot budget (~ resolution)
    jpeg_quality: int
    settle_seconds: float  # pause after an action batch before the screenshot
    type_chunk_delay: float  # pause between typed chunks
    ui_auto: bool = True  # attach the UI element list to every screenshot


SPEEDS: dict[str, SpeedProfile] = {
    "default": SpeedProfile(
        name="default",
        label="Default",
        effort="medium",
        openai_effort="low",
        fast_mode=False,
        max_visual_tokens=2700,  # ~1920x1080
        jpeg_quality=85,
        settle_seconds=0.35,
        type_chunk_delay=0.01,
    ),
    "fast": SpeedProfile(
        name="fast",
        label="Fast",
        effort="low",
        openai_effort="low",
        fast_mode=True,
        max_visual_tokens=2000,  # ~1600x900
        jpeg_quality=80,
        settle_seconds=0.18,
        type_chunk_delay=0.004,
    ),
    "fastest": SpeedProfile(
        name="fastest",
        label="Fastest",
        effort="low",
        openai_effort="minimal",
        fast_mode=True,
        max_visual_tokens=1400,  # ~1366x768
        jpeg_quality=75,
        settle_seconds=0.08,
        type_chunk_delay=0.0,
        ui_auto=False,  # elements on request only: fewer tokens per step
    ),
}


def get_speed(name: str) -> SpeedProfile:
    return SPEEDS.get(name, SPEEDS["default"])
