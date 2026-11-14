"""Unit tests for the Unicorn HAT Mini & gpiozero simulator shims."""

from __future__ import annotations

import os

import pytest
from PIL import Image

os.environ["UNICORN_SIM_HEADLESS"] = "1"

from _unicorn_sim.state import get_state
from gpiozero import Button
from unicornhatmini import UnicornHATMini


@pytest.fixture(autouse=True)
def reset_simulator_state() -> None:
    os.environ["UNICORN_SIM_HEADLESS"] = "1"
    get_state().reset()


def test_default_shape_and_double_buffering() -> None:
    uhm = UnicornHATMini()
    assert uhm.get_shape() == (17, 7)

    uhm.set_pixel(3, 2, 255, 128, 64)
    pixels_before, _, _ = get_state().snapshot_display()
    assert pixels_before[3][2] == (0, 0, 0)

    uhm.show()
    pixels_after, _, _ = get_state().snapshot_display()
    assert pixels_after[3][2] == (255, 128, 64)

    # clear() only clears staging until show() is called
    uhm.clear()
    pixels_still_shown, _, _ = get_state().snapshot_display()
    assert pixels_still_shown[3][2] == (255, 128, 64)

    uhm.show()
    pixels_cleared, _, _ = get_state().snapshot_display()
    assert pixels_cleared[3][2] == (0, 0, 0)


def test_rotations_match_pimoroni_mapping() -> None:
    uhm = UnicornHATMini()

    # 90 deg: logical shape (7, 17), (x, y) -> physical (16 - y, x)
    uhm.set_rotation(90)
    assert uhm.get_shape() == (7, 17)
    uhm.clear()
    uhm.set_pixel(2, 5, 10, 20, 30)
    uhm.show()
    pixels, _, _ = get_state().snapshot_display()
    assert pixels[16 - 5][2] == (10, 20, 30)

    # 180 deg: logical shape (17, 7), (x, y) -> physical (16 - x, 6 - y)
    uhm.set_rotation(180)
    assert uhm.get_shape() == (17, 7)
    uhm.clear()
    uhm.set_pixel(1, 2, 40, 50, 60)
    uhm.show()
    pixels, _, _ = get_state().snapshot_display()
    assert pixels[16 - 1][6 - 2] == (40, 50, 60)

    # 270 deg: logical shape (7, 17), (x, y) -> physical (y, 6 - x)
    uhm.set_rotation(270)
    assert uhm.get_shape() == (7, 17)
    uhm.clear()
    uhm.set_pixel(1, 4, 70, 80, 90)
    uhm.show()
    pixels, _, _ = get_state().snapshot_display()
    assert pixels[4][6 - 1] == (70, 80, 90)


def test_invalid_rotation_and_brightness_raise() -> None:
    uhm = UnicornHATMini()
    with pytest.raises(ValueError):
        uhm.set_rotation(45)
    with pytest.raises(ValueError):
        uhm.set_brightness(1.5)
    with pytest.raises(ValueError):
        uhm.set_brightness(-0.1)


def test_set_image_offset_and_wrap() -> None:
    uhm = UnicornHATMini()
    img = Image.new("RGB", (2, 2), (0, 0, 0))
    img.putpixel((0, 0), (255, 0, 0))
    img.putpixel((1, 0), (0, 255, 0))

    uhm.set_image(img, offset_x=0, offset_y=0, wrap=False)
    uhm.show()
    pixels, _, _ = get_state().snapshot_display()
    assert pixels[0][0] == (255, 0, 0)
    assert pixels[1][0] == (0, 255, 0)
    assert pixels[2][0] == (0, 0, 0)

    uhm.set_image(img, offset_x=0, offset_y=0, wrap=True)
    uhm.show()
    pixels_wrapped, _, _ = get_state().snapshot_display()
    assert pixels_wrapped[2][0] == (255, 0, 0)
    assert pixels_wrapped[3][0] == (0, 255, 0)


def test_gpiozero_button_polling_and_callbacks() -> None:
    state = get_state()
    btn_a = Button(UnicornHATMini.BUTTON_A)
    btn_b = Button("GPIO6")

    assert btn_a.pin.number == 5
    assert btn_b.pin.number == 6
    assert not btn_a.is_pressed

    events: list[str] = []
    btn_a.when_pressed = lambda b: events.append(f"down:{b.pin.number}")
    btn_a.when_released = lambda: events.append("up")

    for cb in state.set_button_pressed(5, True):
        cb()
    assert btn_a.is_pressed
    assert btn_a.value == 1
    assert events == ["down:5"]

    # Repeated press state does not re-fire edge callback
    assert state.set_button_pressed(5, True) == []

    for cb in state.set_button_pressed(5, False):
        cb()
    assert not btn_a.is_pressed
    assert events == ["down:5", "up"]


def test_cli_runner_executes_script(tmp_path) -> None:
    from _unicorn_sim.cli import main as cli_main

    script = tmp_path / "mini_script.py"
    script.write_text(
        "from unicornhatmini import UnicornHATMini\n"
        "uhm = UnicornHATMini()\n"
        "uhm.set_pixel(0, 0, 12, 34, 56)\n"
        "uhm.show()\n"
    )

    rc = cli_main([str(script)])
    assert rc == 0
    pixels, _, _ = get_state().snapshot_display()
    assert pixels[0][0] == (12, 34, 56)


def test_clean_exit_allows_cleanup_show_in_except_block() -> None:
    uhm = UnicornHATMini()
    uhm.set_pixel(0, 0, 255, 0, 0)
    uhm.show()

    # Simulate user pressing Esc / closing window
    get_state().request_quit()

    cleaned_up = False
    try:
        uhm.show()
    except KeyboardInterrupt:
        # Standard Pimoroni cleanup block: must NOT raise a second KeyboardInterrupt
        uhm.clear()
        uhm.show()
        cleaned_up = True

    assert cleaned_up
    pixels, _, _ = get_state().snapshot_display()
    assert pixels[0][0] == (0, 0, 0)


