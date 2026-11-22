#!/usr/bin/env python3
"""Static LED channel & 4-corner palette diagnostic for Unicorn HAT Mini.

Tests the 4 hardware-uniform Simon Says colors (plus Magenta & Yellow for
comparison) with zero background SPI traffic between button presses:

  [A] Pure Red        (255,   0,   0)
  [B] Deep Royal Blue (  0,   0, 255)
  [X] Ice Cyan        (  0, 255, 220)  (tap again to compare Magenta / Yellow)
  [Y] Emerald Green   (  0, 240,   0)
"""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

_REPO_ROOT = str(Path(__file__).resolve().parents[1])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from gpiozero import Button

from games.common import create_display

PIN_A = 5
PIN_B = 6
PIN_X = 16
PIN_Y = 24

X_PRESETS: tuple[tuple[str, tuple[int, int, int]], ...] = (
    ("Ice Cyan (Simon X default)", (0, 255, 220)),
    ("Magenta (R+B test)", (255, 0, 180)),
    ("Yellow (R+G test)", (255, 180, 0)),
)

PRIMARY_MODES: dict[str, tuple[str, tuple[int, int, int]]] = {
    "A": ("Pure Red", (255, 0, 0)),
    "B": ("Deep Royal Blue", (0, 0, 255)),
    "Y": ("Emerald Green", (0, 240, 0)),
}


def main() -> None:
    uhm = create_display(rotation=0)
    is_sim = hasattr(uhm, "_state")
    lock = threading.Lock()
    x_idx = -1
    pending_action: list[str] = ["X"]

    def trigger(action: str) -> None:
        with lock:
            pending_action.append(action)

    btn_a = Button(PIN_A)
    btn_b = Button(PIN_B)
    btn_x = Button(PIN_X)
    btn_y = Button(PIN_Y)

    btn_a.when_pressed = lambda: trigger("A")
    btn_b.when_pressed = lambda: trigger("B")
    btn_x.when_pressed = lambda: trigger("X")
    btn_y.when_pressed = lambda: trigger("Y")

    print(
        "Unicorn HAT Mini — Static LED Channel Diagnostic\n"
        "  [X] Ice Cyan (tap again to compare Magenta / Yellow)\n"
        "  [A] Pure Red   |   [B] Deep Royal Blue   |   [Y] Emerald Green\n"
        "  Press Ctrl+C (or Esc in simulator) to exit."
    )

    try:
        while True:
            action: str | None = None
            with lock:
                if pending_action:
                    action = pending_action.pop()
                    pending_action.clear()

            if action == "X":
                x_idx = (x_idx + 1) % len(X_PRESETS)
                label, (r, g, b) = X_PRESETS[x_idx]
                uhm.set_all(r, g, b)
                uhm.show()
                print(f"  -> {label}: RGB({r}, {g}, {b})")
            elif action in PRIMARY_MODES:
                label, (r, g, b) = PRIMARY_MODES[action]
                uhm.set_all(r, g, b)
                uhm.show()
                print(f"  -> {label}: RGB({r}, {g}, {b})")
            elif is_sim:
                uhm.show()

            time.sleep(1 / 30)
    except KeyboardInterrupt:
        uhm.clear()
        uhm.show()
    finally:
        for btn in (btn_a, btn_b, btn_x, btn_y):
            btn.close()


if __name__ == "__main__":
    main()
