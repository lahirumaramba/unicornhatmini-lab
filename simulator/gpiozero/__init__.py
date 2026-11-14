"""Minimal drop-in `gpiozero` shim for Unicorn HAT Mini tactile buttons."""

from __future__ import annotations

import inspect
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from _unicorn_sim.renderer import get_renderer
from _unicorn_sim.state import get_state

__all__ = ["Button", "Pin"]


@dataclass(frozen=True)
class Pin:
    """Represents a BCM GPIO pin (`button.pin.number`)."""

    number: int

    def __str__(self) -> str:
        return f"GPIO{self.number}"


def _parse_pin_number(pin: int | str | Pin) -> int:
    if isinstance(pin, Pin):
        return pin.number
    if isinstance(pin, int):
        return pin
    text = str(pin).strip().upper()
    for prefix in ("GPIO", "BCM"):
        if text.startswith(prefix):
            return int(text[len(prefix) :])
    return int(text)


def _invoke_callback(callback: Callable[..., Any] | None, button: Button) -> None:
    """Invoke a `gpiozero`-style callback accepting either 0 args or `(button,)`."""
    if callback is None:
        return
    try:
        sig = inspect.signature(callback)
        positional = [
            p
            for p in sig.parameters.values()
            if p.kind
            in (
                inspect.Parameter.POSITIONAL_ONLY,
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
            )
        ]
        has_varargs = any(
            p.kind == inspect.Parameter.VAR_POSITIONAL
            for p in sig.parameters.values()
        )
        if len(positional) >= 1 or has_varargs:
            callback(button)
        else:
            callback()
    except (ValueError, TypeError):
        # Built-ins or callables without inspectable signature default to 0-arg
        callback()


class Button:
    """Simulated `gpiozero.Button` supporting polling (`is_pressed`) and callbacks."""

    def __init__(
        self,
        pin: int | str | Pin,
        *,
        pull_up: bool | None = True,
        active_state: bool | None = None,
        bounce_time: float | None = None,
        hold_time: float = 1.0,
        hold_repeat: bool = False,
        pin_factory: Any = None,
    ) -> None:
        pin_num = _parse_pin_number(pin)
        self._pin = Pin(number=pin_num)
        self._pull_up = pull_up
        self._active_state = active_state
        self._bounce_time = bounce_time
        self._hold_time = hold_time
        self._hold_repeat = hold_repeat
        self._closed = False

        self.when_pressed: Callable[..., Any] | None = None
        self.when_released: Callable[..., Any] | None = None

        self._state = get_state()
        self._state.register_button(pin_num, self)

    @property
    def pin(self) -> Pin:
        return self._pin

    @property
    def is_pressed(self) -> bool:
        if self._closed:
            return False
        if not self._state.runner_active and not self._state.headless:
            renderer = get_renderer()
            if not self._state.quit_requested:
                renderer.pump_events()
            if self._state.quit_requested:
                renderer.close()
                self._state.check_interrupted()
        else:
            self._state.check_interrupted()
        return self._state.is_button_pressed(self._pin.number)

    @property
    def value(self) -> int:
        return 1 if self.is_pressed else 0

    def wait_for_press(self, timeout: float | None = None) -> bool:
        pump_fn = (
            None
            if (self._state.runner_active or self._state.headless)
            else get_renderer().pump_and_render
        )
        return self._state.wait_for_button_state(
            self._pin.number, True, timeout=timeout, pump_fn=pump_fn
        )

    def wait_for_release(self, timeout: float | None = None) -> bool:
        pump_fn = (
            None
            if (self._state.runner_active or self._state.headless)
            else get_renderer().pump_and_render
        )
        return self._state.wait_for_button_state(
            self._pin.number, False, timeout=timeout, pump_fn=pump_fn
        )

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._state.unregister_button(self._pin.number, self)

    def _fire_pressed(self) -> None:
        if not self._closed:
            _invoke_callback(self.when_pressed, self)

    def _fire_released(self) -> None:
        if not self._closed:
            _invoke_callback(self.when_released, self)
