"""Unit tests for Game 02: Simon Says (`games/02_simon_says.py`)."""

from __future__ import annotations

import importlib.util
import os
import random
import sys
from pathlib import Path

os.environ["UNICORN_SIM_HEADLESS"] = "1"

from _unicorn_sim.state import get_state
from unicornhatmini import UnicornHATMini


def _load_simon_module():
    path = Path(__file__).resolve().parents[1] / "games" / "02_simon_says.py"
    spec = importlib.util.spec_from_file_location("game_02_simon_says", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["game_02_simon_says"] = mod
    spec.loader.exec_module(mod)
    return mod


def _advance_watch_to_input(game) -> None:
    for _ in range(600):
        if game.state != "WATCH":
            break
        game.update(1 / 60)
    assert game.state == "INPUT"


def test_initial_watch_playback_transitions_to_input_and_ignores_early_press() -> None:
    mod = _load_simon_module()
    events: list[str] = []
    game = mod.SimonSaysGame(rng=random.Random(7), on_sound=events.append)

    assert game.state == "WATCH"
    assert len(game.sequence) == 1
    first_corner = game.sequence[0]

    # Button presses while Simon is demonstrating are ignored
    assert game.press("A") is False
    assert game.state == "WATCH"

    _advance_watch_to_input(game)
    assert events == [f"note_{first_corner}"]
    assert game.input_index == 0


def test_expanding_corner_wave_and_fade_across_all_four_corners() -> None:
    mod = _load_simon_module()
    get_state().reset()
    uhm = UnicornHATMini()
    uhm.set_rotation(0)

    game = mod.SimonSaysGame(rng=random.Random(11))
    # Verify idle state lights the 4 physical corners softly while outer quadrant stays dark
    game.render(uhm)
    uhm.show()
    pixels, _, _ = get_state().snapshot_display()
    assert pixels[0][0] == mod.CORNER_SPECS["A"].idle_rgb
    assert pixels[0][6] == mod.CORNER_SPECS["B"].idle_rgb
    assert pixels[16][0] == mod.CORNER_SPECS["X"].idle_rgb
    assert pixels[16][6] == mod.CORNER_SPECS["Y"].idle_rgb
    assert pixels[5][2] == (0, 0, 0)

    # Trigger an expanding pulse on corner X (top-right) and step past expansion
    game._trigger_pulse("X", 0.30)
    game._advance_pulses(mod.PULSE_EXPAND_TIME)
    game.render(uhm)
    uhm.show()
    pixels, _, _ = get_state().snapshot_display()
    assert pixels[16][0] == mod.CORNER_SPECS["X"].active_rgb
    # Outer quadrant pixel (x=11, y=2) is now lit by the expanded color wave
    assert pixels[11][2] != (0, 0, 0)

    # Advance past hold + fade so the outer quadrant cleanly fades back to black
    game._advance_pulses(0.30 + mod.PULSE_FADE_DURATION + 0.05)
    game.render(uhm)
    uhm.show()
    pixels, _, _ = get_state().snapshot_display()
    assert pixels[16][0] == mod.CORNER_SPECS["X"].idle_rgb
    assert pixels[11][2] == (0, 0, 0)


def test_fourteen_round_memory_run_and_speed_tiers() -> None:
    mod = _load_simon_module()
    sfx = mod.build_sound_bank()
    assert sfx.backend == "headless"

    events: list[str] = []

    def on_sound(name: str) -> None:
        events.append(name)
        sfx.play(name)

    get_state().reset()
    uhm = UnicornHATMini()
    uhm.set_rotation(0)

    game = mod.SimonSaysGame(rng=random.Random(42), on_sound=on_sound)
    initial_flash, _ = game.playback_timings()

    for expected_round in range(1, 15):
        assert len(game.sequence) == expected_round
        prefix = list(game.sequence)
        _advance_watch_to_input(game)

        for step_idx, corner in enumerate(prefix):
            game.render(uhm)
            uhm.show()
            assert game.press(corner) is True
            if step_idx < len(prefix) - 1:
                assert game.state == "INPUT"

        assert game.state == "WATCH"
        assert game.score == expected_round
        assert game.best_score == expected_round
        assert game.sequence[:expected_round] == prefix

    fast_flash, _ = game.playback_timings()
    assert fast_flash < initial_flash
    assert events.count("round_ok") == 14
    sfx.close()


def test_wrong_press_and_timeout_trigger_dying_expected_hint_and_game_over() -> None:
    mod = _load_simon_module()
    get_state().reset()
    uhm = UnicornHATMini()
    uhm.set_rotation(0)

    events: list[str] = []
    game = mod.SimonSaysGame(rng=random.Random(3), on_sound=events.append)

    # Complete round 1 so score == 1 and is_new_best == True
    _advance_watch_to_input(game)
    assert game.press(game.sequence[0]) is True
    assert game.score == 1

    # On round 2, deliberately press a wrong corner
    _advance_watch_to_input(game)
    expected = game.sequence[0]
    wrong = next(k for k in mod.CORNER_ORDER if k != expected)
    assert game.press(wrong) is False
    assert game.state == "DYING"
    assert game.expected_corner == expected
    assert "wrong" in events

    # Render DYING frame (blink_on == True at state_timer == 0.02)
    game.update(0.02)
    game.render(uhm)
    uhm.show()
    pixels, _, _ = get_state().snapshot_display()
    spec = mod.CORNER_SPECS[expected]
    assert pixels[spec.anchor_x][spec.anchor_y] == spec.active_rgb

    # Advance into GAME_OVER
    game.update(mod.DEATH_ANIM_DURATION + 0.05)
    assert game.state == "GAME_OVER"
    assert "new_best" in events
    game.render(uhm)
    uhm.show()

    #Also verify 3-digit score layout renders cleanly
    game.score = 125
    game.render(uhm)
    uhm.show()

    # Early restart press before cooldown is ignored
    assert game.press("A") is False
    assert game.state == "GAME_OVER"

    game.update(mod.RESTART_COOLDOWN + 0.05)
    assert game.press("A") is True
    assert game.state == "WATCH"
    assert events[-1] == "ready"

    # Also test input inactivity timeout
    _advance_watch_to_input(game)
    game.update(mod.INPUT_TIMEOUT + 0.05)
    assert game.state == "DYING"
