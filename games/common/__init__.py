"""Shared pure-Python helpers for Unicorn HAT Mini games (display, audio, palettes)."""

from games.common.display import (
    DEFAULT_BRIGHTNESS,
    SAFE_SPI_SPEED_HZ,
    DisplayPacer,
    create_display,
    resolve_brightness,
)
from games.common.sound import SAMPLE_RATE, SoundBank, make_sequence, make_wav

__all__ = [
    "DEFAULT_BRIGHTNESS",
    "SAFE_SPI_SPEED_HZ",
    "SAMPLE_RATE",
    "DisplayPacer",
    "SoundBank",
    "create_display",
    "make_sequence",
    "make_wav",
    "resolve_brightness",
]
