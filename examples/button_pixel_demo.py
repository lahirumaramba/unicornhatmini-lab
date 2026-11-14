#!/usr/bin/env python3
"""Simple Unicorn HAT Mini demo: launch pixels across the board with A/B/X/Y.

Starts with a blank 17x7 board. Pressing A or B launches a colored pixel from
the left edge toward the right; pressing X or Y launches one from the right
edge toward the left on a random row.
"""

import random
import time

from gpiozero import Button
from unicornhatmini import UnicornHATMini

uhm = UnicornHATMini()
uhm.set_brightness(0.2)
width, height = uhm.get_shape()

button_a = Button(5)   # Top-left
button_b = Button(6)   # Bottom-left
button_x = Button(16)  # Top-right
button_y = Button(24)  # Bottom-right

# Active pixels: each item is [x, y, dx, (r, g, b)]
pixels = []


def spawn_left(color):
    pixels.append([0, random.randrange(height), 1, color])


def spawn_right(color):
    pixels.append([width - 1, random.randrange(height), -1, color])


button_a.when_pressed = lambda: spawn_left((255, 60, 80))    # Red
button_b.when_pressed = lambda: spawn_left((0, 210, 255))    # Cyan
button_x.when_pressed = lambda: spawn_right((255, 200, 0))   # Gold
button_y.when_pressed = lambda: spawn_right((50, 255, 100))  # Green

uhm.clear()
uhm.show()
print("Press A/B (left) or X/Y (right) to launch pixels! Ctrl+C / Esc to exit.")

try:
    while True:
        uhm.clear()
        next_pixels = []
        for x, y, dx, (r, g, b) in pixels:
            if 0 <= x < width:
                uhm.set_pixel(x, y, r, g, b)
                next_pixels.append([x + dx, y, dx, (r, g, b)])
        pixels = next_pixels

        uhm.show()
        time.sleep(0.05)
except KeyboardInterrupt:
    uhm.clear()
    uhm.show()
