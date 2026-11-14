"""Thread-safe shared state for the Unicorn HAT Mini simulator."""

from __future__ import annotations

import os
import threading
import weakref
from collections.abc import Callable
from typing import TYPE_CHECKING, TypeAlias

if TYPE_CHECKING:
    from gpiozero import Button

RGB: TypeAlias = tuple[int, int, int]

PHYSICAL_COLS = 17
PHYSICAL_ROWS = 7

PIN_A = 5
PIN_B = 6
PIN_X = 16
PIN_Y = 24

VALID_ROTATIONS = (0, 90, 180, 270)


class WindowClosedInterrupt(KeyboardInterrupt):
    """Raised once when the user closes the simulator window or presses Esc."""


def _clamp_byte(value: int | float) -> int:
    return max(0, min(255, int(value)))


class SimulatorState:
    """Holds the 17x7 LED double-buffer, display settings, and button states."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._button_cond = threading.Condition(self._lock)
        self._listeners: dict[int, weakref.WeakSet[Button]] = {}
        self.reset()

    def reset(self) -> None:
        """Reset buffers, brightness, rotation, and button states to defaults."""
        with self._lock:
            self._staging: list[list[RGB]] = [
                [(0, 0, 0) for _ in range(PHYSICAL_ROWS)]
                for _ in range(PHYSICAL_COLS)
            ]
            self._display: list[list[RGB]] = [
                [(0, 0, 0) for _ in range(PHYSICAL_ROWS)]
                for _ in range(PHYSICAL_COLS)
            ]
            self._brightness: float = 0.2
            self._rotation: int = 0
            self._button_states: dict[int, bool] = {
                PIN_A: False,
                PIN_B: False,
                PIN_X: False,
                PIN_Y: False,
            }
            self._listeners.clear()
            self._quit_requested: bool = False
            self._quit_raised: bool = False
            self._runner_active: bool = False
            self._button_cond.notify_all()

    @property
    def headless(self) -> bool:
        return os.environ.get("UNICORN_SIM_HEADLESS", "").lower() in ("1", "true", "yes")

    @property
    def runner_active(self) -> bool:
        with self._lock:
            return self._runner_active

    @runner_active.setter
    def runner_active(self, value: bool) -> None:
        with self._lock:
            self._runner_active = value

    @property
    def quit_requested(self) -> bool:
        with self._lock:
            return self._quit_requested

    def request_quit(self) -> None:
        with self._lock:
            self._quit_requested = True
            self._button_cond.notify_all()

    def consume_quit_interrupt(self) -> bool:
        """Return True the first time a quit interrupt should be raised, False thereafter."""
        with self._lock:
            if self._quit_requested and not self._quit_raised:
                self._quit_raised = True
                return True
            return False

    def check_interrupted(self) -> None:
        """Raise WindowClosedInterrupt once if the simulator window was closed."""
        if self.consume_quit_interrupt():
            raise WindowClosedInterrupt("Simulator window closed")

    # --- Display configuration & pixel buffer ---

    def set_brightness(self, brightness: float) -> None:
        if not 0.0 <= brightness <= 1.0:
            raise ValueError("Brightness must be between 0.0 and 1.0")
        with self._lock:
            self._brightness = float(brightness)

    def get_brightness(self) -> float:
        with self._lock:
            return self._brightness

    def set_rotation(self, rotation: int) -> None:
        if rotation not in VALID_ROTATIONS:
            raise ValueError(f"Rotation must be one of {VALID_ROTATIONS}")
        with self._lock:
            self._rotation = rotation

    def get_rotation(self) -> int:
        with self._lock:
            return self._rotation

    def get_shape(self) -> tuple[int, int]:
        with self._lock:
            if self._rotation in (90, 270):
                return (PHYSICAL_ROWS, PHYSICAL_COLS)
            return (PHYSICAL_COLS, PHYSICAL_ROWS)

    def _logical_to_physical(self, x: int, y: int) -> tuple[int, int]:
        """Map logical (x, y) coordinates to physical (0..16, 0..6) coordinates.

        Matches pimoroni/unicornhatmini-python's exact rotation transforms.
        """
        width, height = self.get_shape()
        if not (0 <= x < width and 0 <= y < height):
            raise IndexError(
                f"Pixel ({x}, {y}) out of bounds for shape ({width}, {height})"
            )

        if self._rotation == 0:
            return (x, y)
        if self._rotation == 90:
            return (PHYSICAL_COLS - 1 - y, x)
        if self._rotation == 180:
            return (PHYSICAL_COLS - 1 - x, PHYSICAL_ROWS - 1 - y)
        # 270
        return (y, PHYSICAL_ROWS - 1 - x)

    def set_pixel(self, x: int, y: int, r: int, g: int, b: int) -> None:
        rgb: RGB = (_clamp_byte(r), _clamp_byte(g), _clamp_byte(b))
        with self._lock:
            px, py = self._logical_to_physical(x, y)
            self._staging[px][py] = rgb

    def set_all(self, r: int, g: int, b: int) -> None:
        rgb: RGB = (_clamp_byte(r), _clamp_byte(g), _clamp_byte(b))
        with self._lock:
            for px in range(PHYSICAL_COLS):
                for py in range(PHYSICAL_ROWS):
                    self._staging[px][py] = rgb

    def clear(self) -> None:
        self.set_all(0, 0, 0)

    def commit_display(self) -> None:
        """Copy the staging buffer into the active display buffer (`show()`)."""
        with self._lock:
            for px in range(PHYSICAL_COLS):
                self._display[px][:] = self._staging[px][:]

    def snapshot_display(self) -> tuple[list[list[RGB]], float, dict[int, bool]]:
        """Return a thread-safe snapshot of (pixels, brightness, button_states)."""
        with self._lock:
            pixels = [col[:] for col in self._display]
            return pixels, self._brightness, dict(self._button_states)

    # --- Button registration & events ---

    def register_button(self, pin: int, button: Button) -> None:
        with self._lock:
            self._button_states.setdefault(pin, False)
            if pin not in self._listeners:
                self._listeners[pin] = weakref.WeakSet()
            self._listeners[pin].add(button)

    def unregister_button(self, pin: int, button: Button) -> None:
        with self._lock:
            listeners = self._listeners.get(pin)
            if listeners is not None:
                listeners.discard(button)

    def is_button_pressed(self, pin: int) -> bool:
        with self._lock:
            return self._button_states.get(pin, False)

    def set_button_pressed(self, pin: int, pressed: bool) -> list[Callable[[], None]]:
        """Update button state and return edge-triggered callbacks to run outside lock."""
        callbacks: list[Callable[[], None]] = []
        with self._lock:
            previous = self._button_states.get(pin, False)
            if previous == pressed:
                return callbacks
            self._button_states[pin] = pressed
            self._button_cond.notify_all()

            listeners = list(self._listeners.get(pin, ()))
            for btn in listeners:
                if pressed:
                    callbacks.append(btn._fire_pressed)
                else:
                    callbacks.append(btn._fire_released)
        return callbacks

    def wait_for_button_state(
        self,
        pin: int,
        target: bool,
        timeout: float | None = None,
        pump_fn: Callable[[], None] | None = None,
    ) -> bool:
        """Wait until button reaches `target` state (or timeout elapses)."""
        import time

        deadline = None if timeout is None else (time.monotonic() + timeout)
        while True:
            self.check_interrupted()
            if pump_fn is not None:
                pump_fn()
            with self._lock:
                if self._button_states.get(pin, False) is target:
                    return True
                if deadline is not None:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        return False
                    wait_slice = min(0.016, remaining)
                else:
                    wait_slice = 0.016
                if pump_fn is None:
                    self._button_cond.wait(timeout=wait_slice)
            if pump_fn is not None:
                time.sleep(0.008)


_GLOBAL_STATE = SimulatorState()


def get_state() -> SimulatorState:
    return _GLOBAL_STATE
