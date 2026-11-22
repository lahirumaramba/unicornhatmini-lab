"""Unit tests for Game 01: Mattel Auto Race (`games/01_auto_race.py`)."""

from __future__ import annotations

import importlib.util
import os
import random
import sys
from pathlib import Path

os.environ["UNICORN_SIM_HEADLESS"] = "1"

from unicornhatmini import UnicornHATMini


def _load_auto_race_module():
    path = Path(__file__).resolve().parents[1] / "games" / "01_auto_race.py"
    spec = importlib.util.spec_from_file_location("game_01_auto_race", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["game_01_auto_race"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_steering_and_gears_clamp_and_emit_sfx() -> None:
    mod = _load_auto_race_module()
    events: list[str] = []
    game = mod.AutoRaceGame(rng=random.Random(1), on_sound=events.append)

    assert game.lane == 1
    game.steer_left()
    game.steer_left()  # Clamped at lane 0 -> no duplicate steer sound
    assert game.lane == 0
    assert events == ["steer"]

    game.steer_right()
    game.steer_right()
    game.steer_right()  # Clamped at lane 2
    assert game.lane == 2
    assert events.count("steer") == 3

    events.clear()
    assert game.gear == 1
    for _ in range(5):
        game.gear_up()
    assert game.gear == 4
    assert events == ["shift_up_2", "shift_up_3", "shift_up_4"]

    events.clear()
    for _ in range(5):
        game.gear_down()
    assert game.gear == 1
    assert events == ["shift_down", "shift_down", "shift_down"]


def test_collision_pushes_back_and_downshifts() -> None:
    mod = _load_auto_race_module()
    events: list[str] = []
    game = mod.AutoRaceGame(rng=random.Random(2), on_sound=events.append)
    game.gear = 4
    game.lane = 1
    game.player_y = 8.0
    game.traffic = [mod.TrafficCar(lane=1, y=7.8)]

    game.update(0.05)
    assert game.gear == 1
    assert game.player_y > 10.0
    assert game.bump_timer > 0.0
    assert len(game.traffic) == 0
    assert "crash" in events


def test_traffic_spawner_never_blocks_all_three_lanes() -> None:
    mod = _load_auto_race_module()
    game = mod.AutoRaceGame(rng=random.Random(99))
    game.lap = 3  # Maximum traffic density
    for _ in range(50):
        game._spawn_traffic_row()
        top_lanes = {c.lane for c in game.traffic if c.y < 5.0}
        assert len(top_lanes) <= 2
        for c in game.traffic:
            c.y += 5.5


def test_engine_pulses_laps_win_time_up_and_sound_bank() -> None:
    mod = _load_auto_race_module()
    uhm = UnicornHATMini()
    uhm.set_rotation(90)

    sfx = mod.build_sound_bank()
    assert sfx.backend == "headless"

    events: list[str] = []

    def on_sound(name: str) -> None:
        events.append(name)
        sfx.play(name)

    game = mod.AutoRaceGame(rng=random.Random(7), on_sound=on_sound)

    # Engine tick fires in Gear 1 after 0.25s
    game.traffic = []
    game.update(0.26)
    assert "engine_1" in events

    # Intermediate lap completion emits "lap", final lap emits "win"
    game.lap = 2
    game.gear = 4
    game.player_y = 0.5
    game.traffic = []
    game.update(0.1)
    assert game.state == "RACING"
    assert game.lap == 3
    assert "lap" in events

    game.player_y = 0.5
    game.traffic = []
    game.update(0.1)
    assert game.state == "WIN"
    assert "win" in events
    game.render(uhm)
    uhm.show()

    # After 0.6s cooldown, steering restarts a fresh race and emits "ready"
    game.update(0.7)
    game.steer_left()
    assert game.state == "RACING"
    assert game.lap == 0
    assert events[-1] == "ready"

    # Low-time warning pip & TIME_UP horn
    events.clear()
    game.time_left = 4.2
    game.update(0.1)
    assert "low_time" in events

    game.time_left = 0.05
    game.update(0.1)
    assert game.state == "TIME_UP"
    assert "time_up" in events
    game.render(uhm)
    uhm.show()
    sfx.close()
