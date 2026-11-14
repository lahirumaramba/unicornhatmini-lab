"""Unicorn HAT Mini — Portable 5x7 Pixel Marquee Scroll Demo.

100% compatible with BOTH the desktop simulator and a real Raspberry Pi
Unicorn HAT Mini—uses a built-in crisp 5x7 pixel font so no external .ttf
font files are needed on either machine.

Run on Mac simulator:
    uv run python examples/scroll_demo.py
    uv run python examples/scroll_demo.py "HELLO YOUTUBE!"

Run on Raspberry Pi:
    python3 examples/scroll_demo.py

Controls:
    Button A (Pin 5)  : Cycle color palette (Rainbow / Cyber / Gold / Matrix)
    Button B (Pin 6)  : Switch preset message
    Button X (Pin 16) : Cycle scroll speed (Normal / Fast / Chill)
    Button Y (Pin 24) : Pause / Resume scrolling
"""

from __future__ import annotations

import colorsys
import sys
import time

from gpiozero import Button
from unicornhatmini import UnicornHATMini

# Unicorn HAT Mini physical button BCM GPIO pins
PIN_A = 5
PIN_B = 6
PIN_X = 16
PIN_Y = 24

# Built-in crisp 5x7 pixel bitmap font: 5 column bytes per glyph, LSB = top row (y=0).
FONT_5X7: dict[str, tuple[int, ...]] = {
    " ": (0x00, 0x00, 0x00),
    "!": (0x5F,),
    '"': (0x07, 0x00, 0x07),
    "#": (0x14, 0x7F, 0x14, 0x7F, 0x14),
    "$": (0x24, 0x2A, 0x7F, 0x2A, 0x12),
    "%": (0x23, 0x13, 0x08, 0x64, 0x62),
    "&": (0x36, 0x49, 0x55, 0x22, 0x50),
    "'": (0x07,),
    "(": (0x1C, 0x22, 0x41),
    ")": (0x41, 0x22, 0x1C),
    "*": (0x0E, 0x1F, 0x3E, 0x1F, 0x0E),  # Crisp 5-wide pixel heart icon!
    "+": (0x08, 0x08, 0x3E, 0x08, 0x08),
    ",": (0x50, 0x30),
    "-": (0x08, 0x08, 0x08, 0x08),
    ".": (0x60, 0x60),
    "/": (0x20, 0x10, 0x08, 0x04, 0x02),
    "0": (0x3E, 0x51, 0x49, 0x45, 0x3E),
    "1": (0x42, 0x7F, 0x40),
    "2": (0x42, 0x61, 0x51, 0x49, 0x46),
    "3": (0x21, 0x41, 0x45, 0x4B, 0x31),
    "4": (0x18, 0x14, 0x12, 0x7F, 0x10),
    "5": (0x27, 0x45, 0x45, 0x45, 0x39),
    "6": (0x3C, 0x4A, 0x49, 0x49, 0x30),
    "7": (0x01, 0x71, 0x09, 0x05, 0x03),
    "8": (0x36, 0x49, 0x49, 0x49, 0x36),
    "9": (0x06, 0x49, 0x49, 0x29, 0x1E),
    ":": (0x36, 0x36),
    ";": (0x56, 0x36),
    "<": (0x08, 0x14, 0x22, 0x41),
    "=": (0x14, 0x14, 0x14, 0x14),
    ">": (0x41, 0x22, 0x14, 0x08),
    "?": (0x02, 0x01, 0x51, 0x09, 0x06),
    "@": (0x32, 0x49, 0x79, 0x41, 0x3E),
    "A": (0x7E, 0x11, 0x11, 0x11, 0x7E),
    "B": (0x7F, 0x49, 0x49, 0x49, 0x36),
    "C": (0x3E, 0x41, 0x41, 0x41, 0x22),
    "D": (0x7F, 0x41, 0x41, 0x22, 0x1C),
    "E": (0x7F, 0x49, 0x49, 0x49, 0x41),
    "F": (0x7F, 0x09, 0x09, 0x09, 0x01),
    "G": (0x3E, 0x41, 0x49, 0x49, 0x7A),
    "H": (0x7F, 0x08, 0x08, 0x08, 0x7F),
    "I": (0x41, 0x7F, 0x41),
    "J": (0x20, 0x40, 0x41, 0x3F, 0x01),
    "K": (0x7F, 0x08, 0x14, 0x22, 0x41),
    "L": (0x7F, 0x40, 0x40, 0x40, 0x40),
    "M": (0x7F, 0x02, 0x0C, 0x02, 0x7F),
    "N": (0x7F, 0x04, 0x08, 0x10, 0x7F),
    "O": (0x3E, 0x41, 0x41, 0x41, 0x3E),
    "P": (0x7F, 0x09, 0x09, 0x09, 0x06),
    "Q": (0x3E, 0x41, 0x51, 0x21, 0x5E),
    "R": (0x7F, 0x09, 0x19, 0x29, 0x46),
    "S": (0x46, 0x49, 0x49, 0x49, 0x31),
    "T": (0x01, 0x01, 0x7F, 0x01, 0x01),
    "U": (0x3F, 0x40, 0x40, 0x40, 0x3F),
    "V": (0x1F, 0x20, 0x40, 0x20, 0x1F),
    "W": (0x3F, 0x40, 0x38, 0x40, 0x3F),
    "X": (0x63, 0x14, 0x08, 0x14, 0x63),
    "Y": (0x07, 0x08, 0x70, 0x08, 0x07),
    "Z": (0x61, 0x51, 0x49, 0x45, 0x43),
    "_": (0x40, 0x40, 0x40, 0x40, 0x40),
}

PRESET_MESSAGES = [
    "HELLO UNICORN HAT MINI * ",
    "SAME CODE -> MAC + RASPBERRY PI! * ",
    "17X7 RGB PIXEL LAB * PRESS A B X Y   ",
]

PALETTE_NAMES = ("Rainbow Wave", "Cyber Neon", "Solar Gold", "Matrix Green")
SPEED_STEPS = (15.0, 25.0, 8.5)  # Columns per second


def build_text_columns(text: str, pad_cols: int = 17) -> list[int]:
    """Rasterize `text` into a list of 7-bit vertical column bitmasks."""
    cols: list[int] = [0x00] * pad_cols
    for ch in text.upper():
        glyph = FONT_5X7.get(ch, FONT_5X7["?"])
        cols.extend(glyph)
        cols.append(0x00)  # 1-column inter-character spacing
    return cols


def color_for_pixel(
    palette_idx: int, x: int, y: int, phase: float
) -> tuple[int, int, int]:
    """Compute `(r, g, b)` for a lit text pixel at `(x, y)`."""
    if palette_idx == 0:
        # Rainbow Wave
        hue = (x / 17.0) * 0.45 + (y / 7.0) * 0.12 - phase * 0.35
        r, g, b = colorsys.hsv_to_rgb(hue % 1.0, 0.85, 1.0)
        return int(r * 255), int(g * 255), int(b * 255)

    if palette_idx == 1:
        # Cyber Neon (Cyan -> Electric Magenta)
        mix = 0.5 + 0.5 * colorsys.hsv_to_rgb((phase * 0.25) % 1.0, 0.0, 1.0)[0]
        t = ((x / 16.0) * 0.7 + (y / 6.0) * 0.3 + phase * 0.3) % 1.0
        wave = abs(t * 2.0 - 1.0)
        _ = mix
        return (
            int(40 + 215 * wave),
            int(240 - 165 * wave),
            255,
        )

    if palette_idx == 2:
        # Solar Gold (Bright Gold top -> Warm Amber bottom)
        row_t = y / 6.0
        return (255, int(215 - 95 * row_t), int(45 * (1.0 - row_t)))

    # Matrix Green (Crisp bright top / phosphor green body)
    row_t = y / 6.0
    return (int(55 * (1.0 - row_t)), int(255 - 55 * row_t), int(95 * (1.0 - row_t)))


def main() -> None:
    uhm = UnicornHATMini()
    uhm.set_brightness(0.2)
    uhm.set_rotation(0)
    width, height = uhm.get_shape()

    messages = (
        [" ".join(sys.argv[1:]) + "   "]
        if len(sys.argv) > 1
        else list(PRESET_MESSAGES)
    )

    state = {
        "palette": 0,
        "msg_idx": 0,
        "speed_idx": 0,
        "paused": False,
        "scroll_pos": 0.0,
    }
    columns = build_text_columns(messages[0], pad_cols=width)

    button_a = Button(PIN_A)
    button_b = Button(PIN_B)
    button_x = Button(PIN_X)
    button_y = Button(PIN_Y)

    def on_a() -> None:
        state["palette"] = (state["palette"] + 1) % len(PALETTE_NAMES)
        print(f"[A] Palette: {PALETTE_NAMES[state['palette']]}")

    def on_b() -> None:
        nonlocal columns
        state["msg_idx"] = (state["msg_idx"] + 1) % len(messages)
        columns = build_text_columns(messages[state["msg_idx"]], pad_cols=width)
        state["scroll_pos"] = 0.0
        print(f"[B] Message: {messages[state['msg_idx']].strip()}")

    def on_x() -> None:
        state["speed_idx"] = (state["speed_idx"] + 1) % len(SPEED_STEPS)
        print(f"[X] Speed: {SPEED_STEPS[state['speed_idx']]:.1f} px/s")

    def on_y() -> None:
        state["paused"] = not state["paused"]
        status = "Paused" if state["paused"] else "Playing"
        print(f"[Y] {status}")

    button_a.when_pressed = on_a
    button_b.when_pressed = on_b
    button_x.when_pressed = on_x
    button_y.when_pressed = on_y

    print("Scroll Demo running! Controls: [A] Color | [B] Message | [X] Speed | [Y] Pause")

    last_t = time.monotonic()
    phase = 0.0

    try:
        while True:
            now = time.monotonic()
            dt = min(0.1, now - last_t)
            last_t = now
            phase += dt

            if not state["paused"]:
                speed = SPEED_STEPS[state["speed_idx"]]
                state["scroll_pos"] = (state["scroll_pos"] + speed * dt) % max(1, len(columns))

            col_offset = int(state["scroll_pos"])
            total_cols = len(columns)
            pal = state["palette"]

            uhm.clear()
            for x in range(width):
                col_bits = columns[(col_offset + x) % total_cols]
                if col_bits == 0:
                    continue
                for y in range(height):
                    if col_bits & (1 << y):
                        r, g, b = color_for_pixel(pal, x, y, phase)
                        uhm.set_pixel(x, y, r, g, b)

            uhm.show()
            time.sleep(1 / 60)
    except KeyboardInterrupt:
        uhm.clear()
        uhm.show()
        for btn in (button_a, button_b, button_x, button_y):
            btn.close()
        print("\nExited scroll demo cleanly.")


if __name__ == "__main__":
    main()
