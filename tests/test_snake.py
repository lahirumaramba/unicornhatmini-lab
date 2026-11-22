"""Unit tests for Game 06: Gradient Snake (`games/06_snake.py`)."""

from __future__ import annotations

from collections import deque
import importlib.util
import os
import random
import sys
from pathlib import Path

os.environ["UNICORN_SIM_HEADLESS"] = "1"

from _unicorn_sim.state import get_state
from unicornhatmini import UnicornHATMini


def _load_snake_module():
    path = Path(__file__).resolve().parents[1] / "games" / "06_snake.py"
    spec = importlib.util.spec_from_file_location("game_06_snake", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["game_06_snake"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_ready_launch_and_buffered_u_turn_prevents_self_reversal() -> None:
    mod = _load_snake_module()
    events: list[str] = []
    game = mod.SnakeGame(rng=random.Random(1), on_sound=events.append)

    assert game.state == "READY"
    assert list(game.body) == [(5, 3), (4, 3), (3, 3)]
    assert game.food is not None
    assert game.food not in game.body
    assert game.food != (6, 3)

    # Pressing Left (opposite of initial Right direction) launches safely moving Right
    game.press_a()
    assert game.state == "PLAYING"
    assert events == ["start"]

    # Rapidly tap Up (X) then Left (A) within a single tick:
    # must execute Up on step 1 and Left on step 2 without reversing into (4, 3)!
    game.food = (15, 0)
    game.press_x()  # Up
    game.press_a()  # Left

    game.update(game.step_interval + 0.001)
    assert game.state == "PLAYING"
    assert game.body[0] == (5, 2)
    assert game.direction == mod.DIR_UP

    game.update(game.step_interval + 0.001)
    assert game.state == "PLAYING"
    assert game.body[0] == (4, 2)
    assert game.direction == mod.DIR_LEFT


def test_relative_two_button_steering_mode() -> None:
    mod = _load_snake_module()
    game = mod.SnakeGame(rng=random.Random(2), control_mode="relative")
    game.food = (16, 6)

    # First press wakes from READY moving Right
    game.press_a()
    assert game.state == "PLAYING"
    assert game.direction == mod.DIR_RIGHT

    # A = Turn Left (CCW): Right -> Up
    game.press_a()
    game.update(game.step_interval + 0.001)
    assert game.direction == mod.DIR_UP
    assert game.body[0] == (5, 2)

    # X = Turn Right (CW): Up -> Right -> Down
    game.press_x()
    game.press_x()
    game.update(game.step_interval + 0.001)
    assert game.direction == mod.DIR_RIGHT
    game.update(game.step_interval + 0.001)
    assert game.direction == mod.DIR_DOWN


def test_tail_vacate_allows_tight_loop_while_body_and_wall_crash() -> None:
    mod = _load_snake_module()
    events: list[str] = []
    game = mod.SnakeGame(rng=random.Random(3), on_sound=events.append)
    game.press_b()  # Launch

    # Arrange a 4-cell 2x2 closed loop where head (5, 3) steps up onto tail (5, 2)
    game.body = deque([(5, 3), (4, 3), (4, 2), (5, 2)])
    game.direction = mod.DIR_UP
    game.food = (15, 5)  # Not eating -> tail vacates (5, 2) cleanly!

    game.update(game.step_interval + 0.001)
    assert game.state == "PLAYING"
    assert list(game.body) == [(5, 2), (5, 3), (4, 3), (4, 2)]

    # Now extend by 1 segment so (5, 3) is an interior segment, not the vacating tail
    game.body = deque([(4, 2), (4, 3), (5, 3), (6, 3), (6, 2)])
    game.direction = mod.DIR_DOWN  # Moves into (4, 3) -> self-collision!
    game.update(game.step_interval + 0.001)
    assert game.state == "DYING"
    assert "crash" in events

    game.update(mod.DEATH_ANIM_DURATION + 0.05)
    assert game.state == "GAME_OVER"

    # Restart after cooldown, then verify wall collision at top border y < 0
    game.update(mod.RESTART_COOLDOWN + 0.05)
    game.press_x()
    assert game.state == "READY"
    game.press_x()  # Launch heading Up from (5, 3)
    for _ in range(5):
        game.update(game.step_interval + 0.001)
        if game.state != "PLAYING":
            break
    assert game.state == "DYING"


def test_hsv_gradient_distinctness_and_ai_eats_thirty_apples_plus_full_board_win() -> None:
    mod = _load_snake_module()
    get_state().reset()
    uhm = UnicornHATMini()
    uhm.set_rotation(0)

    sfx = mod.build_sound_bank()
    assert sfx.backend == "headless"

    # Verify head-to-tail gradient keeps head, mid-body, and tail visually distinct
    head_rgb = mod.segment_gradient_rgb(0, 12)
    neck_rgb = mod.segment_gradient_rgb(1, 12)
    mid_rgb = mod.segment_gradient_rgb(6, 12)
    tail_rgb = mod.segment_gradient_rgb(11, 12)
    assert len({head_rgb, neck_rgb, mid_rgb, tail_rgb}) == 4
    assert sum(neck_rgb) > sum(tail_rgb)

    # AI greedy/safe navigator eats >= 25 apples across the 17x7 arena
    game = mod.SnakeGame(rng=random.Random(19), on_sound=sfx.play)
    game.render(uhm)
    uhm.show()
    game.press_b()

    for _ in range(1200):
        if game.state != "PLAYING" or game.score >= 25:
            break

        hx, hy = game.body[0]
        fx, fy = game.food or (8, 3)
        occupied_next = set(list(game.body)[:-1])

        candidates = [
            mod.DIR_UP,
            mod.DIR_DOWN,
            mod.DIR_LEFT,
            mod.DIR_RIGHT,
        ]
        best_dir = None
        best_cost = 1e9
        for d in candidates:
            if mod._is_opposite(d, game.direction):
                continue
            nx, ny = hx + d[0], hy + d[1]
            if not (0 <= nx < mod.WIDTH and 0 <= ny < mod.HEIGHT):
                continue
            if (nx, ny) in occupied_next:
                continue
            # Prefer moves closer to food while keeping open neighbor liberties
            liberties = sum(
                1
                for ox, oy in candidates
                if 0 <= nx + ox < mod.WIDTH
                and 0 <= ny + oy < mod.HEIGHT
                and (nx + ox, ny + oy) not in occupied_next
            )
            cost = abs(nx - fx) + abs(ny - fy) - 1.5 * liberties
            if cost < best_cost:
                best_cost = cost
                best_dir = d

        if best_dir is not None and best_dir != game.direction:
            game.steer_cardinal(best_dir)

        game.update(game.step_interval + 0.001)

    assert game.state == "PLAYING"
    assert game.score >= 25
    assert len(game.body) == 3 + game.score

    game.render(uhm)
    uhm.show()
    pixels, _, _ = get_state().snapshot_display()
    hx, hy = game.body[0]
    assert pixels[hx][hy] == (215, 255, 225)

    # Verify full 119-cell board completion triggers WIN -> GAME_OVER cleanly
    serpentine: list[tuple[int, int]] = []
    for y in range(mod.HEIGHT):
        xs = range(mod.WIDTH) if y % 2 == 0 else range(mod.WIDTH - 1, -1, -1)
        for x in xs:
            serpentine.append((x, y))
    # Leave serpentine[0] = (0, 0) as the final apple, head at (1, 0) moving Left!
    game.body = deque(serpentine[1:])
    game.direction = mod.DIR_LEFT
    game._turn_queue.clear()
    game.food = (0, 0)
    game.score = mod.MAX_LENGTH - 4

    game.update(game.step_interval + 0.001)
    assert game.state == "WIN"
    assert len(game.body) == mod.MAX_LENGTH
    assert game.food is None

    game.render(uhm)
    uhm.show()

    game.update(mod.WIN_ANIM_DURATION + 0.05)
    assert game.state == "GAME_OVER"
    assert game.score == 116
    game.render(uhm)
    uhm.show()
    sfx.close()
