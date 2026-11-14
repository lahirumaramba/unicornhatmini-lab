"""Unit tests for Game 04: Flappy Pixel (`games/04_flappy_pixel.py`)."""

from __future__ import annotations

import importlib.util
import os
import random
import sys
from pathlib import Path

os.environ["UNICORN_SIM_HEADLESS"] = "1"

from _unicorn_sim.state import get_state
from unicornhatmini import UnicornHATMini


def _load_flappy_module():
    path = Path(__file__).resolve().parents[1] / "games" / "04_flappy_pixel.py"
    spec = importlib.util.spec_from_file_location("game_04_flappy_pixel", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["game_04_flappy_pixel"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_ready_hover_and_first_flap_launches() -> None:
    mod = _load_flappy_module()
    events: list[str] = []
    game = mod.FlappyPixelGame(rng=random.Random(1), on_sound=events.append)

    assert game.state == "READY"
    assert game.bird_row == 3
    game.update(0.25)
    assert game.state == "READY"
    assert 2 <= game.bird_row <= 4

    game.flap()
    assert game.state == "PLAYING"
    assert game.bird_vy == mod.FLAP_VELOCITY
    assert events == ["flap"]


def test_ceiling_clamps_and_floor_triggers_crash_then_game_over() -> None:
    mod = _load_flappy_module()
    events: list[str] = []
    game = mod.FlappyPixelGame(rng=random.Random(2), on_sound=events.append)
    game.flap()
    game.pipes.clear()

    # Repeated flaps clamp softly at ceiling y=0 without killing the player
    for _ in range(8):
        game.flap()
        game.update(0.10)
        game.pipes = [mod.Pipe(x=16.0, gap_top=2, gap_size=3)]
    assert game.state == "PLAYING"
    assert game.bird_y >= 0.0
    assert game.bird_row == 0

    # Stop flapping: gravity pulls bird down past row 6 into floor crash
    for _ in range(30):
        game.pipes = [mod.Pipe(x=16.0, gap_top=2, gap_size=3)]
        game.update(0.05)
        if game.state != "PLAYING":
            break

    assert game.state == "DYING"
    assert "crash" in events

    # Advance past death animation into GAME_OVER, then restart after cooldown
    game.update(mod.DEATH_ANIM_DURATION + 0.05)
    assert game.state == "GAME_OVER"

    # Early mash before RESTART_COOLDOWN is ignored
    game.flap()
    assert game.state == "GAME_OVER"

    game.update(mod.RESTART_COOLDOWN + 0.05)
    game.flap()
    assert game.state == "READY"
    assert events[-1] == "ready"


def test_pipe_scoring_and_wall_collision() -> None:
    mod = _load_flappy_module()
    events: list[str] = []
    game = mod.FlappyPixelGame(rng=random.Random(3), on_sound=events.append)
    game.flap()

    # Place bird safely inside gap rows {2, 3, 4} as pipe crosses BIRD_X (x=3)
    game.pipes = [
        mod.Pipe(x=3.4, gap_top=2, gap_size=3),
        mod.Pipe(x=12.0, gap_top=2, gap_size=3),
    ]
    game.bird_y = 3.0
    game.bird_vy = 0.0

    for _ in range(6):
        game.bird_y = 3.0
        game.bird_vy = 0.0
        game.update(0.04)

    assert game.state == "PLAYING"
    assert game.score == 1
    assert game.best_score == 1
    assert game.is_new_best is True
    assert "score" in events

    # Now place a pipe directly at BIRD_X while bird is at row 0 (blocked by top wall)
    game.pipes = [mod.Pipe(x=float(mod.BIRD_X), gap_top=2, gap_size=3)]
    game.bird_y = 0.0
    game.bird_vy = 0.0
    game.update(0.02)
    assert game.state == "DYING"

    game.update(mod.DEATH_ANIM_DURATION + 0.05)
    assert game.state == "GAME_OVER"
    assert "new_best" in events


def test_pipe_generator_always_leaves_visible_walls_and_reachable_gaps() -> None:
    mod = _load_flappy_module()
    game = mod.FlappyPixelGame(rng=random.Random(42))

    prev_center = game.pipes[0].gap_top + 0.5 * (game.pipes[0].gap_size - 1)
    for i in range(120):
        game.score = i // 2
        game._spawn_next_pipe(16.0 + i * 6.0)
        pipe = game.pipes[-1]
        assert pipe.gap_size in (2, 3)
        # Always >= 1 wall pixel at y=0 and >= 1 wall pixel at y=6
        assert pipe.gap_top >= 1
        assert pipe.gap_top + pipe.gap_size <= mod.HEIGHT - 1
        assert pipe.blocks_row(0)
        assert pipe.blocks_row(mod.HEIGHT - 1)

        center = pipe.gap_top + 0.5 * (pipe.gap_size - 1)
        assert abs(center - prev_center) <= 2.0
        prev_center = center


def test_ai_pilot_can_fly_through_twenty_five_pipes_and_render_all_states() -> None:
    """Verify 60 FPS gameplay balance & LED rendering across all states."""
    mod = _load_flappy_module()
    get_state().reset()
    uhm = UnicornHATMini()
    uhm.set_rotation(0)

    sfx = mod.build_sound_bank()
    assert sfx.backend == "headless"

    game = mod.FlappyPixelGame(rng=random.Random(7), on_sound=sfx.play)
    game.render(uhm)
    uhm.show()

    game.flap()
    flap_cooldown = 0.0
    dt = 1 / 60

    for _ in range(60 * 45):  # Up to 45 simulated seconds
        if game.state != "PLAYING" or game.score >= 25:
            break
        flap_cooldown = max(0.0, flap_cooldown - dt)

        # Look up the next upcoming pipe at or ahead of BIRD_X
        upcoming = [p for p in game.pipes if mod._quantize(p.x) >= mod.BIRD_X]
        target_bottom_row = 3
        if upcoming:
            nxt = min(upcoming, key=lambda p: p.x)
            target_bottom_row = nxt.gap_top + nxt.gap_size - 1

        # Pure discrete-LED pilot: only observes `bird_row` (not sub-pixel float!)
        if (
            flap_cooldown <= 0.0
            and game.bird_row >= target_bottom_row
            and game.bird_vy >= -0.5
        ):
            game.flap()
            flap_cooldown = 0.09

        game.update(dt)

    assert game.state == "PLAYING"
    assert game.score >= 25

    # Render active PLAYING frame and confirm bird pixel is lit on column BIRD_X
    game.render(uhm)
    uhm.show()
    pixels, _, _ = get_state().snapshot_display()
    assert pixels[mod.BIRD_X][game.bird_row] != (0, 0, 0)

    # Render DYING & GAME_OVER (both 2-digit and 3-digit score layouts)
    game._trigger_crash(game.bird_row, [])
    game.render(uhm)
    uhm.show()

    game.update(mod.DEATH_ANIM_DURATION + 0.05)
    assert game.state == "GAME_OVER"
    game.render(uhm)
    uhm.show()

    game.score = 128
    game.render(uhm)
    uhm.show()
    sfx.close()
