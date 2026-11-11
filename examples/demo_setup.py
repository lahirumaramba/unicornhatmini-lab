"""Basic Unicorn HAT Mini setup verification script.

Uses the exact same `unicornhatmini` and `gpiozero` imports as a Raspberry Pi.
Run with either:
    uv run python examples/demo_setup.py
    uv run unicorn-sim examples/demo_setup.py
"""

import colorsys
import time

from gpiozero import Button
from unicornhatmini import UnicornHATMini

BUTTON_LABELS = {
    UnicornHATMini.BUTTON_A: "A",
    UnicornHATMini.BUTTON_B: "B",
    UnicornHATMini.BUTTON_X: "X",
    UnicornHATMini.BUTTON_Y: "Y",
}


def hsv_to_rgb(h: float, s: float, v: float) -> tuple[int, int, int]:
    r, g, b = colorsys.hsv_to_rgb(h % 1.0, s, v)
    return int(r * 255), int(g * 255), int(b * 255)


def main() -> None:
    uhm = UnicornHATMini()
    uhm.set_brightness(0.2)
    uhm.set_rotation(0)
    width, height = uhm.get_shape()

    button_a = Button(UnicornHATMini.BUTTON_A)
    button_b = Button(UnicornHATMini.BUTTON_B)
    button_x = Button(UnicornHATMini.BUTTON_X)
    button_y = Button(UnicornHATMini.BUTTON_Y)

    def on_press(btn: Button) -> None:
        name = BUTTON_LABELS.get(btn.pin.number, str(btn.pin.number))
        print(f"Button {name} pressed (BCM pin {btn.pin.number})")

    for btn in (button_a, button_b, button_x, button_y):
        btn.when_pressed = on_press

    print("Unicorn HAT Mini simulator running. Press A/B/X/Y (or Esc to quit).")

    step = 0.0
    try:
        while True:
            # Draw a gentle background rainbow wave across the 17x7 matrix
            for x in range(width):
                for y in range(height):
                    hue = (x / width) * 0.65 + (y / height) * 0.15 + step
                    r, g, b = hsv_to_rgb(hue, 0.85, 0.90)
                    uhm.set_pixel(x, y, r, g, b)

            # Highlight corner zones white while corresponding buttons are held
            if button_a.is_pressed:  # Top-left
                for x in range(4):
                    for y in range(3):
                        uhm.set_pixel(x, y, 255, 255, 255)

            if button_b.is_pressed:  # Bottom-left
                for x in range(4):
                    for y in range(height - 3, height):
                        uhm.set_pixel(x, y, 255, 255, 255)

            if button_x.is_pressed:  # Top-right
                for x in range(width - 4, width):
                    for y in range(3):
                        uhm.set_pixel(x, y, 255, 255, 255)

            if button_y.is_pressed:  # Bottom-right
                for x in range(width - 4, width):
                    for y in range(height - 3, height):
                        uhm.set_pixel(x, y, 255, 255, 255)

            uhm.show()
            step += 0.012
            time.sleep(1 / 60)
    except KeyboardInterrupt:
        uhm.clear()
        uhm.show()
        print("\nExited cleanly.")


if __name__ == "__main__":
    main()
