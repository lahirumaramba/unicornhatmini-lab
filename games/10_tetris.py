#!/usr/bin/env python3
"""Game 10: Micro Tetris — Unicorn HAT Mini Edition.

Vertical 7x17 portrait stacker (`set_rotation(90)`) with a 7-bag tetromino
randomizer, wall kicks tuned for a 7-column well, ghost landing preview,
line-clear flash animations, synthesized arcade SFX, and a 3x5 pixel score
readout on Game Over (no next-piece HUD clutter).

Hold your Raspberry Pi vertically (90 deg counter-clockwise) or run directly
in the desktop simulator (which automatically rotates to portrait handheld mode):

Controls:
  Button A (Pin 5  / Left Arrow)  : Move Left (tap or hold)
  Button B (Pin 6  / Right Arrow) : Move Right (tap or hold)
  Button X (Pin 16 / Up Arrow)    : Rotate Clockwise
  Button Y (Pin 24 / Down Arrow)  : Soft Drop (tap to step/lock, hold to zip down)
  (On Game Over screen, press any button to play again!)
"""

from __future__ import annotations

import colorsys
import math
import random
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

_REPO_ROOT = str(Path(__file__).resolve().parents[1])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from gpiozero import Button
from unicornhatmini import UnicornHATMini

from games.common import SoundBank, make_sequence, make_wav

# BCM GPIO pins for physical tactile buttons
PIN_A = 5
PIN_B = 6
PIN_X = 16
PIN_Y = 24

WIDTH = 7
HEIGHT = 17

RGB = tuple[int, int, int]
Coord = tuple[int, int]

# Timing & progression constants
BASE_FALL_INTERVAL = 0.65
MIN_FALL_INTERVAL = 0.12
SOFT_DROP_INTERVAL = 0.050
LOCK_DELAY = 0.28
MAX_LOCK_RESETS = 8
DAS_DELAY = 0.18
ARR_INTERVAL = 0.065
CLEAR_ANIM_DURATION = 0.28
DEATH_ANIM_DURATION = 0.55
RESTART_COOLDOWN = 0.30

LINE_SCORE_TABLE = {1: 100, 2: 300, 3: 500, 4: 800}

# Uniform neutral monochrome tone for the landing shadow (distinct from all colored pieces)
GHOST_RGB: RGB = (68, 68, 72)

# Classic 7 tetrominoes: (active_rgb, spawn_x, spawn_y, 4 clockwise rotation states)
# Colors use pure 1- or 2-channel RGB values (0 on unused dies) so 6-bit HT16D35A
# PWM scaling never hits sub-threshold 1-3 LSB forward-voltage variance across LEDs.
TETROMINOES: dict[str, tuple[RGB, int, int, tuple[tuple[Coord, ...], ...]]] = {
    "I": (
        (0, 230, 255),  # Cyan
        1,
        -1,
        (
            ((0, 1), (1, 1), (2, 1), (3, 1)),
            ((2, 0), (2, 1), (2, 2), (2, 3)),
            ((0, 2), (1, 2), (2, 2), (3, 2)),
            ((1, 0), (1, 1), (1, 2), (1, 3)),
        ),
    ),
    "O": (
        (255, 215, 0),  # Gold
        2,
        0,
        (
            ((0, 0), (1, 0), (0, 1), (1, 1)),
            ((0, 0), (1, 0), (0, 1), (1, 1)),
            ((0, 0), (1, 0), (0, 1), (1, 1)),
            ((0, 0), (1, 0), (0, 1), (1, 1)),
        ),
    ),
    "T": (
        (200, 0, 255),  # Amethyst
        2,
        0,
        (
            ((1, 0), (0, 1), (1, 1), (2, 1)),
            ((1, 0), (1, 1), (2, 1), (1, 2)),
            ((0, 1), (1, 1), (2, 1), (1, 2)),
            ((1, 0), (0, 1), (1, 1), (1, 2)),
        ),
    ),
    "S": (
        (0, 240, 0),  # Emerald
        2,
        0,
        (
            ((1, 0), (2, 0), (0, 1), (1, 1)),
            ((1, 0), (1, 1), (2, 1), (2, 2)),
            ((1, 1), (2, 1), (0, 2), (1, 2)),
            ((0, 0), (0, 1), (1, 1), (1, 2)),
        ),
    ),
    "Z": (
        (255, 0, 0),  # Crimson
        2,
        0,
        (
            ((0, 0), (1, 0), (1, 1), (2, 1)),
            ((2, 0), (1, 1), (2, 1), (1, 2)),
            ((0, 1), (1, 1), (1, 2), (2, 2)),
            ((1, 0), (0, 1), (1, 1), (0, 2)),
        ),
    ),
    "J": (
        (0, 85, 255),  # Cobalt
        2,
        0,
        (
            ((0, 0), (0, 1), (1, 1), (2, 1)),
            ((1, 0), (2, 0), (1, 1), (1, 2)),
            ((0, 1), (1, 1), (2, 1), (2, 2)),
            ((1, 0), (1, 1), (0, 2), (1, 2)),
        ),
    ),
    "L": (
        (255, 115, 0),  # Tangerine
        2,
        0,
        (
            ((2, 0), (0, 1), (1, 1), (2, 1)),
            ((1, 0), (1, 1), (1, 2), (2, 2)),
            ((0, 1), (1, 1), (2, 1), (0, 2)),
            ((0, 0), (1, 0), (1, 1), (1, 2)),
        ),
    ),
}

# Candidate (dx, dy) offsets tested on rotation so pieces kick cleanly off walls/floor
WALL_KICK_OFFSETS: tuple[Coord, ...] = (
    (0, 0),
    (-1, 0),
    (1, 0),
    (-2, 0),
    (2, 0),
    (0, -1),
    (-1, -1),
    (1, -1),
)

# Tiny 3x5 pixel glyphs (each row is a 3-bit int, MSB = left pixel)
GLYPHS_3X5: dict[str, tuple[int, int, int, int, int]] = {
    "0": (0b111, 0b101, 0b101, 0b101, 0b111),
    "1": (0b010, 0b110, 0b010, 0b010, 0b111),
    "2": (0b111, 0b001, 0b111, 0b100, 0b111),
    "3": (0b111, 0b001, 0b011, 0b001, 0b111),
    "4": (0b101, 0b101, 0b111, 0b001, 0b001),
    "5": (0b111, 0b100, 0b111, 0b001, 0b111),
    "6": (0b111, 0b100, 0b111, 0b101, 0b111),
    "7": (0b111, 0b001, 0b010, 0b010, 0b010),
    "8": (0b111, 0b101, 0b111, 0b101, 0b111),
    "9": (0b111, 0b101, 0b111, 0b001, 0b111),
}


def _scale_rgb(rgb: RGB, factor: float) -> RGB:
    return (
        min(255, max(0, int(round(rgb[0] * factor)))),
        min(255, max(0, int(round(rgb[1] * factor)))),
        min(255, max(0, int(round(rgb[2] * factor)))),
    )


class TetrisGame:
    """Pure state machine & renderer for 7x17 portrait Micro Tetris."""

    def __init__(
        self,
        rng: random.Random | None = None,
        on_sound: Callable[[str], None] | None = None,
    ) -> None:
        self._rng = rng or random.Random()
        self._on_sound = on_sound
        self._lock = threading.RLock()
        self.best_lines = 0
        self.reset()

    def _emit_sound(self, name: str) -> None:
        if self._on_sound is not None:
            self._on_sound(name)

    def reset(self) -> None:
        with self._lock:
            # States: "PLAYING" | "CLEARING" | "DYING" | "GAME_OVER"
            self.state = "PLAYING"
            self.grid: list[list[RGB | None]] = [
                [None for _ in range(WIDTH)] for _ in range(HEIGHT)
            ]
            self.lines = 0
            self.score = 0
            self.is_new_best = False

            self._bag: list[str] = []
            self.piece_kind = "T"
            self.piece_x = 2
            self.piece_y = 0
            self.piece_rot = 0

            self.fall_timer = 0.0
            self.lock_timer = 0.0
            self._lock_resets = 0
            self.state_timer = 0.0
            self.clearing_rows: list[int] = []

            # Continuous button-hold state (DAS + soft drop)
            self._das_dir = 0
            self._das_timer = 0.0
            self.soft_dropping = False
            self._soft_drop_disarmed = False

            self._spawn_next_piece([])

    @property
    def level(self) -> int:
        return 1 + self.lines // 5

    @property
    def fall_interval(self) -> float:
        return max(MIN_FALL_INTERVAL, BASE_FALL_INTERVAL * (0.86 ** (self.level - 1)))

    # --- Piece Geometry & Collision ---

    def _cells_for(self, kind: str, x: int, y: int, rot: int) -> tuple[Coord, ...]:
        _, _, _, rotations = TETROMINOES[kind]
        offsets = rotations[rot % 4]
        return tuple((x + dx, y + dy) for dx, dy in offsets)

    def active_cells(self) -> tuple[Coord, ...]:
        return self._cells_for(self.piece_kind, self.piece_x, self.piece_y, self.piece_rot)

    def _can_place(self, kind: str, x: int, y: int, rot: int) -> bool:
        for cx, cy in self._cells_for(kind, x, y, rot):
            if cx < 0 or cx >= WIDTH or cy >= HEIGHT:
                return False
            if cy >= 0 and self.grid[cy][cx] is not None:
                return False
        return True

    def _is_grounded(self) -> bool:
        return not self._can_place(
            self.piece_kind, self.piece_x, self.piece_y + 1, self.piece_rot
        )

    def ghost_y(self) -> int:
        gy = self.piece_y
        while self._can_place(self.piece_kind, self.piece_x, gy + 1, self.piece_rot):
            gy += 1
        return gy

    def _next_from_bag(self) -> str:
        if not self._bag:
            self._bag = list(TETROMINOES.keys())
            self._rng.shuffle(self._bag)
        return self._bag.pop()

    def _spawn_next_piece(self, sounds: list[str]) -> None:
        kind = self._next_from_bag()
        _, sx, sy, _ = TETROMINOES[kind]
        self.piece_kind = kind
        self.piece_x = sx
        self.piece_y = sy
        self.piece_rot = 0
        self.fall_timer = 0.0
        self.lock_timer = 0.0
        self._lock_resets = 0
        self._das_timer = 0.0

        if not self._can_place(kind, sx, sy, 0):
            self._trigger_top_out(sounds)

    # --- Player Input ---

    def _try_restart_on_input(self) -> bool:
        """If on GAME_OVER past cooldown, reset and return True."""
        if self.state == "GAME_OVER" and self.state_timer >= RESTART_COOLDOWN:
            self.reset()
            return True
        return False

    def _reset_lock_if_grounded(self) -> None:
        if self._lock_resets < MAX_LOCK_RESETS:
            self.lock_timer = 0.0
            self._lock_resets += 1

    def _move_horizontal(self, dx: int, sounds: list[str]) -> bool:
        if self.state != "PLAYING":
            return False
        nx = self.piece_x + dx
        if self._can_place(self.piece_kind, nx, self.piece_y, self.piece_rot):
            self.piece_x = nx
            self._reset_lock_if_grounded()
            sounds.append("move")
            return True
        return False

    def move_left(self) -> bool:
        sounds: list[str] = []
        moved = False
        with self._lock:
            if self._try_restart_on_input():
                sounds.append("ready")
            elif self.state == "PLAYING":
                self._das_timer = 0.0
                moved = self._move_horizontal(-1, sounds)
        for s in sounds:
            self._emit_sound(s)
        return moved

    def move_right(self) -> bool:
        sounds: list[str] = []
        moved = False
        with self._lock:
            if self._try_restart_on_input():
                sounds.append("ready")
            elif self.state == "PLAYING":
                self._das_timer = 0.0
                moved = self._move_horizontal(1, sounds)
        for s in sounds:
            self._emit_sound(s)
        return moved

    def rotate(self) -> bool:
        sounds: list[str] = []
        rotated = False
        with self._lock:
            if self._try_restart_on_input():
                sounds.append("ready")
            elif self.state == "PLAYING":
                next_rot = (self.piece_rot + 1) % 4
                for kx, ky in WALL_KICK_OFFSETS:
                    nx = self.piece_x + kx
                    ny = self.piece_y + ky
                    if self._can_place(self.piece_kind, nx, ny, next_rot):
                        self.piece_x = nx
                        self.piece_y = ny
                        self.piece_rot = next_rot
                        self._reset_lock_if_grounded()
                        sounds.append("rotate")
                        rotated = True
                        break
        for s in sounds:
            self._emit_sound(s)
        return rotated

    def press_down(self) -> None:
        """Step down 1 row immediately (or lock immediately if grounded)."""
        sounds: list[str] = []
        with self._lock:
            if self._try_restart_on_input():
                sounds.append("ready")
            elif self.state == "PLAYING":
                self._soft_drop_disarmed = False
                self.fall_timer = 0.0
                if self._can_place(
                    self.piece_kind, self.piece_x, self.piece_y + 1, self.piece_rot
                ):
                    self.piece_y += 1
                    self.score += 1
                    sounds.append("move")
                else:
                    self._lock_active_piece(sounds)
        for s in sounds:
            self._emit_sound(s)

    def hard_drop(self) -> int:
        """Instantly drop active piece to ghost row and lock it; returns rows dropped."""
        sounds: list[str] = []
        dropped = 0
        with self._lock:
            if self._try_restart_on_input():
                sounds.append("ready")
            elif self.state == "PLAYING":
                gy = self.ghost_y()
                dropped = max(0, gy - self.piece_y)
                self.piece_y = gy
                self.score += dropped * 2
                self._lock_active_piece(sounds)
        for s in sounds:
            self._emit_sound(s)
        return dropped

    def sync_held_inputs(
        self,
        *,
        left: bool = False,
        right: bool = False,
        down: bool = False,
    ) -> None:
        """Update held-button flags for smooth horizontal auto-shift and soft drop."""
        with self._lock:
            if not down:
                self._soft_drop_disarmed = False

            if self.state != "PLAYING":
                self._das_dir = 0
                self._das_timer = 0.0
                self.soft_dropping = False
                return

            self.soft_dropping = down and not self._soft_drop_disarmed

            desired_dir = (-1 if left else 0) + (1 if right else 0)
            if desired_dir == 0:
                self._das_dir = 0
                self._das_timer = 0.0
            elif desired_dir != self._das_dir:
                self._das_dir = desired_dir
                self._das_timer = 0.0

    # --- Simulation Step ---

    def update(self, dt: float) -> None:
        if dt <= 0.0:
            return

        sounds: list[str] = []
        with self._lock:
            if self.state == "GAME_OVER":
                self.state_timer += dt
                return

            if self.state == "DYING":
                self.state_timer += dt
                if self.state_timer >= DEATH_ANIM_DURATION:
                    self.state = "GAME_OVER"
                    self.state_timer = 0.0
                    if self.is_new_best and self.lines > 0:
                        sounds.append("new_best")
            elif self.state == "CLEARING":
                self.state_timer += dt
                if self.state_timer >= CLEAR_ANIM_DURATION:
                    self._finish_line_clear(sounds)
            elif self.state == "PLAYING":
                self._step_playing(dt, sounds)

        for s in sounds:
            self._emit_sound(s)

    def _step_playing(self, dt: float, sounds: list[str]) -> None:
        # 1. Horizontal Delayed Auto-Shift (DAS) when holding Left or Right
        if self._das_dir != 0:
            self._das_timer += dt
            while self._das_timer >= DAS_DELAY and self.state == "PLAYING":
                self._das_timer -= ARR_INTERVAL
                if not self._move_horizontal(self._das_dir, sounds):
                    self._das_timer = DAS_DELAY - ARR_INTERVAL
                    break

        # 2. Gravity / Soft-drop descent
        interval = (
            min(SOFT_DROP_INTERVAL, self.fall_interval)
            if self.soft_dropping
            else self.fall_interval
        )
        self.fall_timer += dt
        while self.fall_timer >= interval and self.state == "PLAYING":
            self.fall_timer -= interval
            if self._can_place(
                self.piece_kind, self.piece_x, self.piece_y + 1, self.piece_rot
            ):
                self.piece_y += 1
                if self.soft_dropping:
                    self.score += 1
            else:
                self.fall_timer = 0.0
                break

        # 3. Lock delay while resting on floor or stack
        if self.state == "PLAYING":
            if self._is_grounded():
                self.lock_timer += dt
                if self.lock_timer >= LOCK_DELAY:
                    self._lock_active_piece(sounds)
            else:
                self.lock_timer = 0.0

    def _lock_active_piece(self, sounds: list[str]) -> None:
        active_rgb, _, _, _ = TETROMINOES[self.piece_kind]
        locked_rgb = _scale_rgb(active_rgb, 0.72)
        cells = self.active_cells()

        clipped_ceiling = False
        for cx, cy in cells:
            if cy < 0:
                clipped_ceiling = True
            elif 0 <= cx < WIDTH and 0 <= cy < HEIGHT:
                self.grid[cy][cx] = locked_rgb

        self.soft_dropping = False
        self._soft_drop_disarmed = True
        self.lock_timer = 0.0

        if clipped_ceiling:
            self._trigger_top_out(sounds)
            return

        full_rows = [
            y for y in range(HEIGHT) if all(cell is not None for cell in self.grid[y])
        ]
        if full_rows:
            self.clearing_rows = full_rows
            self.state = "CLEARING"
            self.state_timer = 0.0
            sounds.append("tetris" if len(full_rows) >= 4 else "clear")
        else:
            sounds.append("lock")
            self._spawn_next_piece(sounds)

    def _finish_line_clear(self, sounds: list[str]) -> None:
        cleared_set = set(self.clearing_rows)
        count = len(cleared_set)
        remaining_rows = [
            row for y, row in enumerate(self.grid) if y not in cleared_set
        ]
        empty_rows: list[list[RGB | None]] = [
            [None for _ in range(WIDTH)] for _ in range(count)
        ]
        self.grid = empty_rows + remaining_rows
        self.clearing_rows = []

        if count > 0:
            prev_level = self.level
            self.lines += count
            self.score += LINE_SCORE_TABLE.get(count, count * 200) * prev_level
            if self.lines > self.best_lines:
                self.best_lines = self.lines
                self.is_new_best = True

        self.state = "PLAYING"
        self.state_timer = 0.0
        self._spawn_next_piece(sounds)

    def _trigger_top_out(self, sounds: list[str]) -> None:
        self.state = "DYING"
        self.state_timer = 0.0
        self.soft_dropping = False
        self._das_dir = 0
        sounds.append("top_out")

    # --- Rendering onto UnicornHATMini (7x17 portrait grid) ---

    def _draw_glyph(
        self,
        uhm: UnicornHATMini,
        char: str,
        ox: int,
        oy: int,
        color: RGB,
    ) -> None:
        rows = GLYPHS_3X5.get(char)
        if rows is None:
            return
        r, g, b = color
        for dy, mask in enumerate(rows):
            for dx in range(3):
                if mask & (1 << (2 - dx)):
                    uhm.set_pixel(ox + dx, oy + dy, r, g, b)

    def render(self, uhm: UnicornHATMini) -> None:
        with self._lock:
            uhm.clear()

            if self.state == "GAME_OVER":
                self._render_game_over(uhm)
                return

            # 1. Locked blocks in the 7x17 well
            for y in range(HEIGHT):
                for x in range(WIDTH):
                    cell = self.grid[y][x]
                    if cell is not None:
                        uhm.set_pixel(x, y, *cell)

            # 2. Active falling piece + faint landing ghost
            if self.state == "PLAYING":
                active_rgb, _, _, _ = TETROMINOES[self.piece_kind]
                gy = self.ghost_y()
                if gy - self.piece_y >= 2:
                    for gx, g_row in self._cells_for(
                        self.piece_kind, self.piece_x, gy, self.piece_rot
                    ):
                        if 0 <= gx < WIDTH and 0 <= g_row < HEIGHT:
                            if self.grid[g_row][gx] is None:
                                uhm.set_pixel(gx, g_row, *GHOST_RGB)

                piece_rgb = active_rgb
                if self.lock_timer > 0.0:
                    # Subtle brightness pulse while lock delay counts down
                    pulse = 0.78 + 0.22 * math.cos(
                        (self.lock_timer / LOCK_DELAY) * math.pi * 2.0
                    )
                    piece_rgb = _scale_rgb(active_rgb, pulse)

                for cx, cy in self.active_cells():
                    if 0 <= cx < WIDTH and 0 <= cy < HEIGHT:
                        uhm.set_pixel(cx, cy, *piece_rgb)
                return

            # 3. Line-clear flash sweep
            if self.state == "CLEARING":
                progress = min(1.0, self.state_timer / CLEAR_ANIM_DURATION)
                is_quad = len(self.clearing_rows) >= 4
                for y in self.clearing_rows:
                    for x in range(WIDTH):
                        if progress < 0.45:
                            uhm.set_pixel(x, y, 255, 255, 255)
                        else:
                            fade = max(0.0, 1.0 - (progress - 0.45) / 0.55)
                            if is_quad:
                                hue = (x / WIDTH + progress * 1.5) % 1.0
                                r, g, b = [
                                    int(c * 255 * fade)
                                    for c in colorsys.hsv_to_rgb(hue, 0.75, 1.0)
                                ]
                                uhm.set_pixel(x, y, r, g, b)
                            else:
                                uhm.set_pixel(
                                    x,
                                    y,
                                    int(255 * fade),
                                    int(230 * fade),
                                    int(90 * fade),
                                )
                return

            # 4. Top-out curtain wipe (bottom-to-top ember shutter)
            if self.state == "DYING":
                progress = min(1.0, self.state_timer / DEATH_ANIM_DURATION)
                curtain_rows = int(round(progress * HEIGHT))
                for i in range(curtain_rows):
                    y = HEIGHT - 1 - i
                    if not (0 <= y < HEIGHT):
                        continue
                    is_leading = i == curtain_rows - 1
                    rgb = (255, 95, 70) if is_leading else (55, 22, 32)
                    for x in range(WIDTH):
                        uhm.set_pixel(x, y, *rgb)

    def _render_game_over(self, uhm: UnicornHATMini) -> None:
        # Decorative tetromino border bars at top (y=0..1) and bottom (y=15..16)
        palette: tuple[RGB, ...] = tuple(
            spec[0] for spec in TETROMINOES.values()
        )
        for x in range(WIDTH):
            if self.is_new_best and self.lines > 0:
                hue = (x / WIDTH + self.state_timer * 0.6) % 1.0
                r, g, b = [int(c * 255) for c in colorsys.hsv_to_rgb(hue, 0.85, 0.9)]
                uhm.set_pixel(x, 0, r, g, b)
                uhm.set_pixel(x, HEIGHT - 1, r, g, b)
            else:
                pulse = 0.55 + 0.35 * math.sin(self.state_timer * 3.2 + x * 0.6)
                uhm.set_pixel(x, 0, *_scale_rgb(palette[x], pulse * 0.7))
                uhm.set_pixel(x, HEIGHT - 1, *_scale_rgb(palette[(x + 3) % 7], pulse * 0.7))

        # Lines cleared readout in crisp 3x5 digits across the 7-column well
        if self.lines < 100:
            digits = f"{self.lines:02d}"
            if self.is_new_best and self.lines > 0:
                lead_rgb = (110, 90, 25) if self.lines < 10 else (255, 215, 45)
                ones_rgb = (255, 235, 95)
            else:
                lead_rgb = (45, 55, 72) if self.lines < 10 else (210, 230, 255)
                ones_rgb = (240, 248, 255)
            self._draw_glyph(uhm, digits[0], 0, 6, lead_rgb)
            self._draw_glyph(uhm, digits[1], 4, 6, ones_rgb)
        else:
            capped = min(999, self.lines)
            digits = f"{capped:03d}"
            main_rgb = (255, 220, 55) if self.is_new_best else (235, 245, 255)
            self._draw_glyph(uhm, digits[0], 2, 3, main_rgb)
            self._draw_glyph(uhm, digits[1], 0, 9, main_rgb)
            self._draw_glyph(uhm, digits[2], 4, 9, main_rgb)


def build_sound_bank() -> SoundBank:
    """Create the retro arcade SoundBank for Micro Tetris."""
    return SoundBank(
        {
            "move": make_wav(320, 380, duration=0.028, volume=0.18, waveform="triangle"),
            "rotate": make_wav(440, 680, duration=0.048, volume=0.24, waveform="synth"),
            "lock": make_wav(195, 110, duration=0.055, volume=0.26, waveform="triangle"),
            "clear": make_sequence(
                [(523.25, 0.05), (659.25, 0.05), (783.99, 0.09)],
                gap=0.006,
                volume=0.30,
                waveform="synth",
            ),
            "tetris": make_sequence(
                [
                    (523.25, 0.045),
                    (659.25, 0.045),
                    (783.99, 0.045),
                    (1046.50, 0.055),
                    (1318.51, 0.13),
                ],
                gap=0.006,
                volume=0.32,
                waveform="synth",
            ),
            "new_best": make_sequence(
                [(523.25, 0.055), (659.25, 0.055), (783.99, 0.055), (1046.50, 0.14)],
                gap=0.008,
                volume=0.30,
                waveform="synth",
            ),
            "top_out": make_sequence(
                [(392.0, 293.66, 0.09), (293.66, 196.0, 0.11), (196.0, 110.0, 0.16)],
                gap=0.008,
                volume=0.32,
                waveform="square",
            ),
            "ready": make_wav(523.25, 783.99, duration=0.06, volume=0.24, waveform="synth"),
        }
    )


def main() -> None:
    uhm = UnicornHATMini()
    uhm.set_brightness(0.25)
    uhm.set_rotation(90)  # Vertical 7x17 portrait well

    sfx = build_sound_bank()
    game = TetrisGame(on_sound=sfx.play)

    button_a = Button(PIN_A)
    button_b = Button(PIN_B)
    button_x = Button(PIN_X)
    button_y = Button(PIN_Y)

    button_a.when_pressed = game.move_left
    button_b.when_pressed = game.move_right
    button_x.when_pressed = game.rotate
    button_y.when_pressed = game.press_down

    print(
        f"Micro Tetris (7x17 Handheld) running! [audio: {sfx.backend}]\n"
        "  [A / Left]  Move Left   |  [B / Right] Move Right\n"
        "  [X / Up]    Rotate      |  [Y / Down]  Drop (tap or hold)\n"
        "  Press Esc or Ctrl+C to quit."
    )

    # On physical HT16D35A hardware (`uhm.disp` present, no simulator `_state`),
    # only push SPI frames when the 6-bit pixel buffer actually changes so we don't
    # hammer Display RAM 60x/sec mid-PWM scan while a piece sits on the same row.
    is_hardware = hasattr(uhm, "disp") and not hasattr(uhm, "_state")
    last_hw_frame: tuple[tuple[int, int, int], ...] | None = None

    last_t = time.monotonic()
    try:
        while True:
            now = time.monotonic()
            dt = min(0.05, now - last_t)
            last_t = now

            game.sync_held_inputs(
                left=button_a.is_pressed,
                right=button_b.is_pressed,
                down=button_y.is_pressed,
            )
            game.update(dt)
            game.render(uhm)

            if is_hardware:
                hw_frame = tuple((c[0], c[1], c[2]) for c in uhm.disp)
                if hw_frame != last_hw_frame:
                    uhm.show()
                    last_hw_frame = hw_frame
            else:
                uhm.show()

            time.sleep(1 / 60)
    except KeyboardInterrupt:
        uhm.clear()
        uhm.show()
    finally:
        for btn in (button_a, button_b, button_x, button_y):
            btn.close()
        sfx.close()


if __name__ == "__main__":
    main()
