"""Hardware-tuned display setup & SPI frame pacing for Unicorn HAT Mini.

1. Diffuser-Calibrated Brightness (`DEFAULT_BRIGHTNESS = 0.50`):
   A 0.40 mm white PLA diffuser (`enclosure/`) scatters and absorbs ~55-60% of
   raw LED flux to form uniform 2.1 mm square pixels. Using `0.50` restores
   punchy daylight visibility and lifts dim colors well above the 1-3 LSB floor
   of the HT16D35A's 6-bit (`0..63`) PWM. Override anytime via
   `UNICORN_BRIGHTNESS=0.25` (or up to `1.0`).

2. Clean HT16D35A SPI Pacing (`SAFE_SPI_SPEED_HZ = 500_000` + `DisplayPacer`):
   Runs SPI at 500 kHz, compares quantized 6-bit PWM frames, and caps hardware
   SPI pushes to 30 Hz with lossless trailing-edge convergence.
"""

from __future__ import annotations

import os
import time

from unicornhatmini import UnicornHATMini

DEFAULT_BRIGHTNESS = 0.50
SAFE_SPI_SPEED_HZ = 500_000
MAX_HW_FPS = 30.0


def resolve_brightness(default: float = DEFAULT_BRIGHTNESS) -> float:
    """Return display brightness in `[0.05, 1.0]`, honoring `UNICORN_BRIGHTNESS`."""
    raw = os.environ.get("UNICORN_BRIGHTNESS")
    if raw is not None:
        try:
            return max(0.05, min(1.0, float(raw)))
        except ValueError:
            pass
    return max(0.05, min(1.0, default))


def create_display(
    *,
    rotation: int = 0,
    brightness: float | None = None,
    spi_max_speed_hz: int = SAFE_SPI_SPEED_HZ,
) -> UnicornHATMini:
    """Create and configure a `UnicornHATMini` with diffuser-friendly defaults."""
    uhm = UnicornHATMini(spi_max_speed_hz=spi_max_speed_hz)
    uhm.set_brightness(
        resolve_brightness() if brightness is None else max(0.05, min(1.0, brightness))
    )
    uhm.set_rotation(rotation)
    return uhm


class DisplayPacer:
    """Dirty-frame & rate-limited `uhm.show()` helper for HT16D35A SPI hardware.

    In the desktop simulator, every `sync()` call forwards directly to
    `uhm.show()` at full 60 FPS. On physical hardware, `sync()` quantizes
    `uhm.disp` to the HT16D35A's 6-bit (`0..63`) PWM levels, skips identical
    frames completely, and paces SPI transfers to `max_hw_fps`.
    """

    def __init__(self, uhm: UnicornHATMini, *, max_hw_fps: float = MAX_HW_FPS) -> None:
        self._uhm = uhm
        self.is_hardware = hasattr(uhm, "disp") and not hasattr(uhm, "_state")
        self._min_interval = 1.0 / max(1.0, max_hw_fps)
        self._last_pwm_frame: tuple[tuple[int, int, int], ...] | None = None
        self._last_show_t: float = -1e9

    def _quantized_hw_frame(self) -> tuple[tuple[int, int, int], ...]:
        brightness = float(getattr(self._uhm, "brightness", DEFAULT_BRIGHTNESS))
        scale = brightness * 63.0 / 255.0
        return tuple(
            (int(c[0] * scale), int(c[1] * scale), int(c[2] * scale))
            for c in self._uhm.disp  # type: ignore[attr-defined]
        )

    def sync(self, now: float | None = None) -> bool:
        """Push staging buffer if needed; returns True when `uhm.show()` ran."""
        if not self.is_hardware:
            self._uhm.show()
            return True

        t = time.monotonic() if now is None else now
        pwm_frame = self._quantized_hw_frame()
        if pwm_frame == self._last_pwm_frame:
            return False
        if (t - self._last_show_t) < self._min_interval:
            return False

        self._uhm.show()
        self._last_pwm_frame = pwm_frame
        self._last_show_t = t
        return True
