"""Unit tests for Game 03: Falling Catcher (`games/03_falling_catcher.py`)."""

from __future__ import annotations

import importlib.util
import os
import random
import sys
from pathlib import Path

os.environ["UNICORN_SIM_HEADLESS"] = "1"

from _unicorn_sim.state import get_state
from unicornhatmini import UnicornHATMini


def _load_catcher_module():
    path = Path(__file__).resolve().parents[1] / "games" / "03_falling_catcher.py"
    spec = importlib.util.spec_from_file_location("game_03_falling_catcher", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["game_03_falling_catcher"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_ready_launch_paddle_clamping_and_das_hold() -> None:
    mod = _load_catcher_module()
    events: list[str] = []
    game = mod.FallingCatcherGame(rng=random.Random(1), on_sound=events.append)

    assert game.state == "READY"
    assert game.paddle_x == 7

    game.move_left()
    assert game.state == "PLAYING"
    assert game.paddle_x == 6
    assert events == ["start"]

    # Hold left via DAS all the way to x=0 and verify clamping
    game.sync_held_inputs(left=True, right=False)
    for _ in range(30):
        game.items.clear()
        game.spawn_timer = 10.0
        game.update(0.04)
    assert game.paddle_x == 0
    assert game.move_left() is False

    # Hold right via DAS all the way to WIDTH - PADDLE_WIDTH (14)
    game.sync_held_inputs(left=False, right=True)
    for _ in range(40):
        game.items.clear()
        game.spawn_timer = 10.0
        game.update(0.04)
    assert game.paddle_x == mod.WIDTH - mod.PADDLE_WIDTH
    assert game.move_right() is False


def test_catching_sparks_bonuses_and_sliding_into_row6_item() -> None:
    mod = _load_catcher_module()
    events: list[str] = []
    game = mod.FallingCatcherGame(rng=random.Random(2), on_sound=events.append)
    game.press_a()  # Launch
    game.spawn_timer = 99.0

    # 1. Falling spark lands on centered paddle (cols 7..9)
    game.items = [mod.FallingItem(x=8, y=5.4, speed=4.0, kind="spark")]
    game.update(0.05)
    assert game.score == 1
    assert game.best_score == 1
    assert "catch" in events

    # 2. Bonus star heals a lost life (up to MAX_LIVES) and awards +3 points
    game.lives = 2
    game.items = [mod.FallingItem(x=7, y=5.4, speed=4.0, kind="bonus")]
    game.update(0.05)
    assert game.score == 4
    assert game.lives == 3
    assert "bonus" in events

    # 3. Last-millisecond horizontal slide INTO a spark already sitting at row 6
    game.paddle_x = 4  # covers 4, 5, 6
    game.items = [mod.FallingItem(x=7, y=6.0, speed=1.0, kind="spark")]
    assert game.move_right() is True  # now covers 5, 6, 7 -> catches x=7!
    assert game.score == 5
    assert game.items == []


def test_missed_sparks_and_hazard_hits_deplete_lives_to_game_over() -> None:
    mod = _load_catcher_module()
    events: list[str] = []
    game = mod.FallingCatcherGame(rng=random.Random(3), on_sound=events.append)
    game.press_a()
    game.spawn_timer = 99.0
    game.paddle_x = 7  # covers 7, 8, 9

    # Hazard falling on empty floor x=0 is harmless!
    game.items = [mod.FallingItem(x=0, y=6.3, speed=4.0, kind="hazard")]
    game.update(0.06)
    assert game.lives == 3

    # Missed bonus on empty floor x=0 is also penalty-free
    game.items = [mod.FallingItem(x=0, y=6.3, speed=4.0, kind="bonus")]
    game.update(0.06)
    assert game.lives == 3

    # Missed spark on x=0 costs 1 life (3 -> 2)
    game.items = [mod.FallingItem(x=0, y=6.3, speed=4.0, kind="spark")]
    game.update(0.06)
    assert game.lives == 2
    assert "damage" in events

    # Catching a red hazard on x=8 costs 1 life (2 -> 1)
    game.items = [mod.FallingItem(x=8, y=5.4, speed=4.0, kind="hazard")]
    game.update(0.05)
    assert game.lives == 1

    # Final hazard hit triggers DYING -> GAME_OVER -> restart via A
    game.items = [mod.FallingItem(x=9, y=5.4, speed=4.0, kind="hazard")]
    game.update(0.05)
    assert game.lives == 0
    assert game.state == "DYING"
    assert "game_over" in events

    game.update(mod.DEATH_ANIM_DURATION + 0.05)
    assert game.state == "GAME_OVER"

    # Early restart before cooldown ignored
    game.press_a()
    assert game.state == "GAME_OVER"

    game.update(mod.RESTART_COOLDOWN + 0.05)
    game.press_a()
    assert game.state == "READY"
    assert events[-1] == "ready"


def test_ai_catcher_scores_thirty_points_and_renders_all_states_without_yellow() -> None:
    mod = _load_catcher_module()
    get_state().reset()
    uhm = UnicornHATMini()
    uhm.set_rotation(0)

    sfx = mod.build_sound_bank()
    assert sfx.backend == "headless"

    game = mod.FallingCatcherGame(rng=random.Random(21), on_sound=sfx.play)
    game.render(uhm)
    uhm.show()
    game.press_a()

    dt = 1 / 60
    move_cd = 0.0
    for _ in range(60 * 50):
        if game.state != "PLAYING" or game.score >= 30:
            break
        move_cd = max(0.0, move_cd - dt)

        # Prioritize lowest falling spark/bonus while avoiding imminent hazards
        good = [it for it in game.items if it.kind != "hazard"]
        danger_cols = {
            it.x for it in game.items if it.kind == "hazard" and it.y >= 4.2
        }

        desired_x = game.paddle_x
        if good:
            target = max(good, key=lambda it: it.y)
            # Pick a paddle_x in [0..14] that covers target.x and avoids danger_cols
            options = [
                px
                for px in range(mod.WIDTH - mod.PADDLE_WIDTH + 1)
                if px <= target.x < px + mod.PADDLE_WIDTH
                and not any(px <= dc < px + mod.PADDLE_WIDTH for dc in danger_cols)
            ]
            if options:
                desired_x = min(options, key=lambda px: abs(px - game.paddle_x))
            else:
                desired_x = max(0, min(mod.WIDTH - mod.PADDLE_WIDTH, target.x - 1))
        elif danger_cols:
            safe = [
                px
                for px in range(mod.WIDTH - mod.PADDLE_WIDTH + 1)
                if not any(px <= dc < px + mod.PADDLE_WIDTH for dc in danger_cols)
            ]
            if safe:
                desired_x = min(safe, key=lambda px: abs(px - game.paddle_x))

        if move_cd <= 0.0:
            if game.paddle_x < desired_x:
                game.move_right()
                move_cd = 0.045
            elif game.paddle_x > desired_x:
                game.move_left()
                move_cd = 0.045

        game.update(dt)

    assert game.state == "PLAYING"
    assert game.score >= 30
    assert game.fall_speed > mod.BASE_FALL_SPEED

    # Render active PLAYING frame and confirm zero R+G yellow pixels exist
    game.catch_flash_timer = 0.0
    game.damage_flash_timer = 0.0
    game.render(uhm)
    uhm.show()
    pixels, _, _ = get_state().snapshot_display()
    for x in range(mod.WIDTH):
        for y in range(mod.HEIGHT):
            r, g, b = pixels[x][y]
            assert not (r > 0 and g > 0 and b == 0)

    # Render DYING & GAME_OVER (both 2-digit and 3-digit layouts)
    game.lives = 1
    game._apply_damage(game.paddle_x + 1, [])
    assert game.state == "DYING"
    game.update(0.2)
    game.render(uhm)
    uhm.show()

    game.update(mod.DEATH_ANIM_DURATION)
    assert game.state == "GAME_OVER"
    game.render(uhm)
    uhm.show()

    game.score = 142
    game.render(uhm)
    uhm.show()
    sfx.close()
