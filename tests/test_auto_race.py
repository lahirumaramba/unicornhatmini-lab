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


def test_steering_and_gears_clamp() -> None:
    mod = _load_auto_race_module()
    game = mod.AutoRaceGame(rng=random.Random(1))

    assert game.lane == 1
    game.steer_left()
    game.steer_left()
    assert game.lane == 0
    game.steer_right()
    game.steer_right()
    game.steer_right()
    assert game.lane == 2

    assert game.gear == 1
    for _ in range(5):
        game.gear_up()
    assert game.gear == 4
    for _ in range(5):
        game.gear_down()
    assert game.gear == 1


def test_collision_pushes_back_and_downshifts() -> None:
    mod = _load_auto_race_module()
    game = mod.AutoRaceGame(rng=random.Random(2))
    game.gear = 4
    game.lane = 1
    game.player_y = 8.0
    game.traffic = [mod.TrafficCar(lane=1, y=7.8)]

    game.update(0.05)
    assert game.gear == 1
    assert game.player_y > 10.0
    assert game.bump_timer > 0.0
    assert len(game.traffic) == 0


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


def test_completing_four_laps_triggers_win_and_renders() -> None:
    mod = _load_auto_race_module()
    uhm = UnicornHATMini()
    uhm.set_rotation(90)

    game = mod.AutoRaceGame(rng=random.Random(7))
    game.lap = 3
    game.gear = 4
    game.player_y = 0.5
    game.traffic = []

    game.update(0.1)
    assert game.state == "WIN"
    game.render(uhm)
    uhm.show()

    # After 0.6s cooldown, steering restarts a fresh race
    game.update(0.7)
    game.steer_left()
    assert game.state == "RACING"
    assert game.lap == 0
