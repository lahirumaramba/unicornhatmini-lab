#!/usr/bin/env python3
"""Simple Unicorn HAT Mini demo: launch pixels across the board with A/B/X/Y.

Starts with a blank 17x7 board. Pressing A or B launches a colored pixel from
the left edge toward the right; pressing X or Y launches one from the right
edge toward the left on a random row, accompanied by synthesized arcade SFX.
"""

import random
import sys
import threading
import time
from pathlib import Path

_REPO_ROOT = str(Path(__file__).resolve().parents[1])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from gpiozero import Button
from unicornhatmini import UnicornHATMini

from games.common import SoundBank, make_wav

sfx = SoundBank(
    {
        "a": make_wav(440, 880, duration=0.095, volume=0.32),     # Rising A4 -> A5
        "b": make_wav(587, 1175, duration=0.095, volume=0.32),    # Rising D5 -> D6
        "x": make_wav(988, 494, duration=0.095, volume=0.32),     # Falling B5 -> B4
        "y": make_wav(1319, 659, duration=0.095, volume=0.32),    # Falling E6 -> E5
        "edge": make_wav(240, 110, duration=0.035, volume=0.14),  # Soft arrival pop
    }
)

uhm = UnicornHATMini()
uhm.set_brightness(0.2)
width, height = uhm.get_shape()

button_a = Button(5)   # Top-left
button_b = Button(6)   # Bottom-left
button_x = Button(16)  # Top-right
button_y = Button(24)  # Bottom-right

# Active pixels: each item is [x, y, dx, (r, g, b)]
pixels: list[list[object]] = []
pixels_lock = threading.Lock()


def spawn_left(color: tuple[int, int, int], sound_name: str) -> None:
    with pixels_lock:
        pixels.append([0, random.randrange(height), 1, color])
    sfx.play(sound_name)


def spawn_right(color: tuple[int, int, int], sound_name: str) -> None:
    with pixels_lock:
        pixels.append([width - 1, random.randrange(height), -1, color])
    sfx.play(sound_name)


button_a.when_pressed = lambda: spawn_left((255, 60, 80), "a")     # Red
button_b.when_pressed = lambda: spawn_left((0, 210, 255), "b")     # Cyan
button_x.when_pressed = lambda: spawn_right((255, 200, 0), "x")    # Gold
button_y.when_pressed = lambda: spawn_right((50, 255, 100), "y")   # Green

uhm.clear()
uhm.show()
print(f"Press A/B (left) or X/Y (right) to launch pixels! [audio: {sfx.backend}]")

try:
    while True:
        uhm.clear()
        hit_edge = False
        with pixels_lock:
            next_pixels: list[list[object]] = []
            for item in pixels:
                x, y, dx, rgb = item  # type: ignore[misc]
                if 0 <= x < width:  # type: ignore[operator]
                    r, g, b = rgb  # type: ignore[misc]
                    uhm.set_pixel(x, y, r, g, b)  # type: ignore[arg-type]
                    next_pixels.append([x + dx, y, dx, rgb])  # type: ignore[operator]
                else:
                    hit_edge = True
            pixels = next_pixels

        if hit_edge:
            sfx.play("edge")

        uhm.show()
        time.sleep(0.05)
except KeyboardInterrupt:
    uhm.clear()
    uhm.show()
finally:
    sfx.close()
