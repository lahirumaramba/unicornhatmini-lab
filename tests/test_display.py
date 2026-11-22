"""Unit tests for `games.common.display` (`create_display` & `DisplayPacer`)."""

from __future__ import annotations

import os

import pytest

os.environ["UNICORN_SIM_HEADLESS"] = "1"

from _unicorn_sim.state import get_state
from games.common.display import (
    DEFAULT_BRIGHTNESS,
    SAFE_SPI_SPEED_HZ,
    DisplayPacer,
    create_display,
    resolve_brightness,
)


class _FakeHardwareUHM:
    """Minimal mock of Pimoroni's hardware `UnicornHATMini` (has `disp`, no `_state`)."""

    def __init__(self, brightness: float = DEFAULT_BRIGHTNESS) -> None:
        self.brightness = brightness
        self.disp = [[0, 0, 0] for _ in range(17 * 7)]
        self.show_calls = 0

    def show(self) -> None:
        self.show_calls += 1


def test_create_display_sets_diffuser_brightness_spi_speed_and_env_override(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    get_state().reset()
    monkeypatch.delenv("UNICORN_BRIGHTNESS", raising=False)

    uhm = create_display(rotation=90)
    assert uhm._spi_max_speed_hz == SAFE_SPI_SPEED_HZ
    assert uhm.get_shape() == (7, 17)
    _, brightness, _ = get_state().snapshot_display()
    assert brightness == pytest.approx(DEFAULT_BRIGHTNESS)

    monkeypatch.setenv("UNICORN_BRIGHTNESS", "0.65")
    assert resolve_brightness() == pytest.approx(0.65)

    monkeypatch.setenv("UNICORN_BRIGHTNESS", "9.9")
    assert resolve_brightness() == pytest.approx(1.0)

    monkeypatch.setenv("UNICORN_BRIGHTNESS", "invalid")
    assert resolve_brightness() == pytest.approx(DEFAULT_BRIGHTNESS)


def test_display_pacer_quantizes_6bit_pwm_and_throttles_hardware_spi() -> None:
    hw = _FakeHardwareUHM(brightness=0.50)
    pacer = DisplayPacer(hw, max_hw_fps=30.0)  # type: ignore[arg-type]
    assert pacer.is_hardware is True

    assert pacer.sync(now=0.0) is True
    assert hw.show_calls == 1

    # Sub-LSB 8-bit change that quantizes to the exact same 6-bit PWM value is skipped
    hw.disp[0] = [1, 0, 0]  # int(1 * 0.50 * 63 / 255) == 0
    assert pacer.sync(now=0.10) is False
    assert hw.show_calls == 1

    # Visible change within < 33.3 ms is deferred...
    hw.disp[0] = [0, 255, 220]
    assert pacer.sync(now=0.015) is False
    assert hw.show_calls == 1

    # ...and flushed once 30 Hz interval elapses (lossless trailing edge)
    assert pacer.sync(now=0.035) is True
    assert hw.show_calls == 2

    # Subsequent identical frames do zero SPI writes
    assert pacer.sync(now=0.100) is False
    assert hw.show_calls == 2
