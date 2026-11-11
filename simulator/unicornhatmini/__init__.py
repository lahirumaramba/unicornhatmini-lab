"""Drop-in simulator replacement for `pimoroni/unicornhatmini-python`."""

from __future__ import annotations

from typing import TYPE_CHECKING

from _unicorn_sim.renderer import get_renderer
from _unicorn_sim.state import (
    PHYSICAL_COLS,
    PHYSICAL_ROWS,
    PIN_A,
    PIN_B,
    PIN_X,
    PIN_Y,
    get_state,
)

if TYPE_CHECKING:
    from PIL import Image

__version__ = "0.1.0"
__all__ = ["UnicornHATMini"]


class UnicornHATMini:
    """Simulated Pimoroni Unicorn HAT Mini (17x7 RGB LED matrix)."""

    COLS = PHYSICAL_COLS
    ROWS = PHYSICAL_ROWS

    BUTTON_A = PIN_A
    BUTTON_B = PIN_B
    BUTTON_X = PIN_X
    BUTTON_Y = PIN_Y

    def __init__(self, spi_max_speed_hz: int = 1_000_000) -> None:
        self._spi_max_speed_hz = spi_max_speed_hz
        self._state = get_state()
        # Lazily open the Pygame window on main thread if not running under CLI
        if not self._state.runner_active and not self._state.headless:
            get_renderer().ensure_initialized()

    def set_brightness(self, brightness: float = 0.2) -> None:
        """Set display brightness between 0.0 and 1.0."""
        self._state.set_brightness(brightness)

    def set_rotation(self, rotation: int = 0) -> None:
        """Set display rotation in degrees: 0, 90, 180, or 270."""
        self._state.set_rotation(rotation)

    def get_shape(self) -> tuple[int, int]:
        """Return logical `(width, height)` accounting for current rotation."""
        return self._state.get_shape()

    def set_pixel(self, x: int, y: int, r: int, g: int, b: int) -> None:
        """Set a single pixel `(x, y)` to `(r, g, b)` in the staging buffer."""
        self._state.set_pixel(x, y, r, g, b)

    def set_all(self, r: int, g: int, b: int) -> None:
        """Set all pixels to `(r, g, b)` in the staging buffer."""
        self._state.set_all(r, g, b)

    def clear(self) -> None:
        """Clear all pixels to `(0, 0, 0)` in the staging buffer."""
        self._state.clear()

    def set_image(
        self,
        image: Image.Image,
        offset_x: int = 0,
        offset_y: int = 0,
        wrap: bool = False,
    ) -> None:
        """Map a `PIL.Image` onto the logical display grid."""
        rgb_image = image.convert("RGB") if image.mode != "RGB" else image
        img_w, img_h = rgb_image.size
        disp_w, disp_h = self.get_shape()

        if img_w == 0 or img_h == 0:
            self.clear()
            return

        for x in range(disp_w):
            ix = x + offset_x
            if wrap:
                ix %= img_w
            for y in range(disp_h):
                iy = y + offset_y
                if wrap:
                    iy %= img_h
                if 0 <= ix < img_w and 0 <= iy < img_h:
                    r, g, b = rgb_image.getpixel((ix, iy))
                    self.set_pixel(x, y, r, g, b)
                else:
                    self.set_pixel(x, y, 0, 0, 0)

    def show(self) -> None:
        """Push the staging buffer to the simulated LEDs and pump window events."""
        self._state.commit_display()
        get_renderer().pump_and_render()
