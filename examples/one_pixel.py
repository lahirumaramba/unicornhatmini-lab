#!/usr/bin/env python3
"""Simple Unicorn HAT Mini demo: one pixel
"""
import random
import time
from unicornhatmini import UnicornHATMini

uhm = UnicornHATMini()
uhm.set_brightness(0.2)
width, height = uhm.get_shape()

uhm.clear()
uhm.show()
print("Show a random pixel on the Unicorn HAT Mini! Ctrl+C / Esc to exit.")

try:
    while True:
        uhm.clear()
        uhm.set_pixel(random.randrange(width), random.randrange(height), 255, 255, 255)

        uhm.show()
        time.sleep(0.05)
except KeyboardInterrupt:
    uhm.clear()
    uhm.show()