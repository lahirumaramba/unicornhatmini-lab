"""Unit tests for Game 10: Micro Tetris (`games/10_tetris.py`)."""

from __future__ import annotations

import importlib.util
import os
import random
import sys
from pathlib import Path

os.environ["UNICORN_SIM_HEADLESS"] = "1"

from _unicorn_sim.state import get_state
from unicornhatmini import UnicornHATMini


def _load_tetris_module():
    path = Path(__file__).resolve().parents[1] / "games" / "10_tetris.py"
    spec = importlib.util.spec_from_file_location("game_10_tetris", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["game_10_tetris"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_seven_bag_randomizer_deals_all_pieces_fairly() -> None:
    mod = _load_tetris_module()
    game = mod.TetrisGame(rng=random.Random(10))

    seen = [game.piece_kind]
    for _ in range(6):
        game._spawn_next_piece([])
        seen.append(game.piece_kind)
    assert set(seen) == set(mod.TETROMINOES.keys())

    # Second bag also deals all 7 distinct tetrominoes
    second_bag = []
    for _ in range(7):
        game._spawn_next_piece([])
        second_bag.append(game.piece_kind)
    assert set(second_bag) == set(mod.TETROMINOES.keys())


def test_movement_clamping_and_wall_kicks_on_7_wide_well() -> None:
    mod = _load_tetris_module()
    events: list[str] = []
    game = mod.TetrisGame(rng=random.Random(1), on_sound=events.append)

    # Place vertical I-piece (rot=3 -> dx=1) flush against left wall (x=-1 -> col 0)
    game.piece_kind = "I"
    game.piece_rot = 3
    game.piece_x = -1
    game.piece_y = 4
    assert all(cx == 0 for cx, _ in game.active_cells())
    assert game.move_left() is False

    # Rotating horizontal kicks right into columns 0..3
    assert game.rotate() is True
    xs = sorted(cx for cx, _ in game.active_cells())
    assert xs == [0, 1, 2, 3]
    assert "rotate" in events

    # Place vertical I-piece (rot=1 -> dx=2) flush against right wall (x=4 -> col 6)
    game.piece_rot = 1
    game.piece_x = 4
    game.piece_y = 4
    assert all(cx == 6 for cx, _ in game.active_cells())
    assert game.move_right() is False

    # Rotating horizontal kicks left by -2 into columns 3..6
    assert game.rotate() is True
    xs_right = sorted(cx for cx, _ in game.active_cells())
    assert xs_right == [3, 4, 5, 6]


def test_line_clear_and_quad_tetris_compaction() -> None:
    mod = _load_tetris_module()
    events: list[str] = []
    game = mod.TetrisGame(rng=random.Random(4), on_sound=events.append)

    # Fill bottom 4 rows in columns 0..5, leaving column 6 open for a vertical I-piece
    fill = (100, 120, 140)
    for y in range(mod.HEIGHT - 4, mod.HEIGHT):
        for x in range(mod.WIDTH - 1):
            game.grid[y][x] = fill
    # Put a marker block above the 4 rows to verify downward compaction
    marker = (222, 111, 55)
    game.grid[mod.HEIGHT - 5][2] = marker

    game.piece_kind = "I"
    game.piece_rot = 1  # Vertical at dx=2
    game.piece_x = 4    # Column 4 + 2 = 6
    game.piece_y = 2

    dropped = game.hard_drop()
    assert dropped > 0
    assert game.state == "CLEARING"
    assert game.clearing_rows == list(range(mod.HEIGHT - 4, mod.HEIGHT))
    assert "tetris" in events

    # Complete clear animation -> rows compact downward by 4
    game.update(mod.CLEAR_ANIM_DURATION + 0.02)
    assert game.state == "PLAYING"
    assert game.lines == 4
    assert game.best_lines == 4
    assert game.is_new_best is True
    assert game.score >= 800
    assert game.grid[mod.HEIGHT - 1][2] == marker
    assert all(game.grid[mod.HEIGHT - 1][x] is None for x in range(mod.WIDTH) if x != 2)


def test_soft_drop_disarms_across_piece_lock_and_das_slides() -> None:
    mod = _load_tetris_module()
    game = mod.TetrisGame(rng=random.Random(9))
    game.piece_kind = "O"
    game.piece_x = 2
    game.piece_y = mod.HEIGHT - 2  # Grounded on floor (occupies rows 15 & 16)

    # Pressing down on a grounded piece locks it immediately and disarms soft-drop
    game.press_down()
    assert game.grid[mod.HEIGHT - 1][2] is not None

    # Holding down from the previous piece stays disarmed until released
    game.sync_held_inputs(down=True)
    assert game.soft_dropping is False
    game.sync_held_inputs(down=False)
    game.sync_held_inputs(down=True)
    assert game.soft_dropping is True
    game.sync_held_inputs(down=False)

    # Holding Right triggers DAS auto-shift to the right wall
    game.piece_kind = "O"
    game.piece_x = 0
    game.piece_y = 2
    game.sync_held_inputs(right=True)
    game.update(mod.DAS_DELAY + 6 * mod.ARR_INTERVAL)
    assert game.piece_x == mod.WIDTH - 2


def test_top_out_game_over_and_restart_cooldown() -> None:
    mod = _load_tetris_module()
    events: list[str] = []
    game = mod.TetrisGame(rng=random.Random(5), on_sound=events.append)
    game.lines = 7
    game.best_lines = 7
    game.is_new_best = True

    # Block spawn area at top of well and force next spawn
    for x in range(mod.WIDTH):
        game.grid[0][x] = (120, 120, 120)
    sounds: list[str] = []
    game._spawn_next_piece(sounds)
    assert game.state == "DYING"
    assert "top_out" in sounds

    game.update(mod.DEATH_ANIM_DURATION + 0.05)
    assert game.state == "GAME_OVER"
    assert "new_best" in events

    # Inputs before RESTART_COOLDOWN are ignored
    game.rotate()
    assert game.state == "GAME_OVER"

    game.update(mod.RESTART_COOLDOWN + 0.05)
    game.rotate()
    assert game.state == "PLAYING"
    assert game.lines == 0
    assert events[-1] == "ready"


def _evaluate_placement(grid: list[list[tuple[int, int, int] | None]], width: int, height: int) -> float:
    """Simple heuristic scorer for AI playtest: reward line clears, penalize holes/height/bumpiness."""
    full_lines = sum(1 for row in grid if all(c is not None for c in row))
    remaining = [row for row in grid if not all(c is not None for c in row)]
    board = [[None] * width for _ in range(full_lines)] + remaining

    col_heights = [0] * width
    holes = 0
    for x in range(width):
        found_top = False
        for y in range(height):
            if board[y][x] is not None:
                if not found_top:
                    col_heights[x] = height - y
                    found_top = True
            elif found_top:
                holes += 1

    agg_height = sum(col_heights)
    bumpiness = sum(abs(col_heights[x] - col_heights[x + 1]) for x in range(width - 1))
    return full_lines * 12.0 - agg_height * 0.55 - holes * 4.5 - bumpiness * 0.35


def test_ai_player_clears_twenty_lines_and_renders_all_states() -> None:
    """Verify 7x17 gameplay balance and LED rendering across PLAYING, CLEARING, DYING, and GAME_OVER."""
    mod = _load_tetris_module()
    get_state().reset()
    uhm = UnicornHATMini()
    uhm.set_rotation(90)
    assert uhm.get_shape() == (7, 17)

    sfx = mod.build_sound_bank()
    assert sfx.backend == "headless"

    game = mod.TetrisGame(rng=random.Random(42), on_sound=sfx.play)
    rendered_clearing = False

    for _ in range(160):
        if game.state != "PLAYING" or game.lines >= 20:
            break

        # Choose best (rot, x) placement for the current active piece
        best_score = -1e9
        best_choice: tuple[int, int] | None = None
        kind = game.piece_kind
        for rot in range(4):
            for x in range(-2, mod.WIDTH + 1):
                if not game._can_place(kind, x, game.piece_y, rot):
                    continue
                gy = game.piece_y
                while game._can_place(kind, x, gy + 1, rot):
                    gy += 1
                cells = game._cells_for(kind, x, gy, rot)
                if any(cy < 0 for _, cy in cells):
                    continue
                sim_grid = [row[:] for row in game.grid]
                for cx, cy in cells:
                    sim_grid[cy][cx] = (200, 200, 200)
                score = _evaluate_placement(sim_grid, mod.WIDTH, mod.HEIGHT)
                if score > best_score:
                    best_score = score
                    best_choice = (rot, x)

        assert best_choice is not None
        target_rot, target_x = best_choice
        while game.piece_rot != target_rot:
            if not game.rotate():
                break
        while game.piece_x < target_x and game.move_right():
            pass
        while game.piece_x > target_x and game.move_left():
            pass

        game.render(uhm)
        uhm.show()

        game.hard_drop()
        if game.state == "CLEARING":
            game.render(uhm)
            uhm.show()
            rendered_clearing = True
            game.update(mod.CLEAR_ANIM_DURATION + 0.02)

    assert game.state == "PLAYING"
    assert game.lines >= 20
    assert rendered_clearing is True

    # Render DYING and GAME_OVER (both 2-digit and 3-digit line counts)
    game._trigger_top_out([])
    game.update(mod.DEATH_ANIM_DURATION * 0.5)
    game.render(uhm)
    uhm.show()

    game.update(mod.DEATH_ANIM_DURATION)
    assert game.state == "GAME_OVER"
    game.render(uhm)
    uhm.show()

    game.lines = 135
    game.render(uhm)
    uhm.show()
    sfx.close()


def test_ghost_shadow_uses_single_neutral_tone_across_pieces() -> None:
    mod = _load_tetris_module()
    get_state().reset()
    uhm = UnicornHATMini()
    uhm.set_rotation(90)

    game = mod.TetrisGame(rng=random.Random(3))
    for kind in ("T", "I", "Z", "O"):
        game.piece_kind = kind
        game.piece_rot = 0
        game.piece_x = 1
        game.piece_y = 1
        gy = game.ghost_y()
        assert gy - game.piece_y >= 2

        game.render(uhm)
        uhm.show()
        pixels, _, _ = get_state().snapshot_display()
        for gx, g_row in game._cells_for(kind, game.piece_x, gy, 0):
            assert pixels[16 - g_row][gx] == mod.GHOST_RGB

