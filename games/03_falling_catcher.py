#!/usr/bin/env python3
"""Game 03: Falling Catcher — Unicorn HAT Mini Edition.

Slide a 3-pixel energy paddle along the bottom row of the 17x7 matrix to catch
falling emerald sparks (and rare ice-cyan shield stars) while dodging crimson
meteors as drop speed ramps up!

Remaining shields (3 -> 1) are encoded directly across the 3 pixels of your
paddle so all 7 rows stay open for falling action, and the entire palette uses
hardware-uniform pure/G+B channels (no R+G yellow speckle).

Controls:
  Button B (Pin 6  / B, S)       : Move Left  (tap or hold; A/Left also works in-game)
  Button Y (Pin 24 / Y, Down)    : Move Right (tap or hold; X/Up also works in-game)
  Button A (Pin 5  / A, W, Left) : Start / Restart on Game Over
"""

from __future__ import annotations

import colorsys
import math
import random
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

_REPO_ROOT = str(Path(__file__).resolve().parents[1])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from gpiozero import Button
from unicornhatmini import UnicornHATMini

from games.common import DisplayPacer, SoundBank, create_display, make_sequence, make_wav

# BCM GPIO pins for physical tactile buttons
PIN_A = 5
PIN_B = 6
PIN_X = 16
PIN_Y = 24

WIDTH = 17
HEIGHT = 7
PADDLE_ROW = HEIGHT - 1  # y = 6
PADDLE_WIDTH = 3
MAX_LIVES = 3

ItemKind = Literal["spark", "hazard", "bonus"]
RGB = tuple[int, int, int]

# Speed, spawning & input repeat constants
BASE_FALL_SPEED = 2.8       # rows / sec at score 0
MAX_FALL_SPEED = 6.4        # rows / sec cap
FALL_ACCEL_PER_PT = 0.075
BASE_SPAWN_INTERVAL = 0.84  # seconds between spawns at score 0
MIN_SPAWN_INTERVAL = 0.36
SPAWN_ACCEL_PER_PT = 0.011
PADDLE_REACH_SPEED = 14.0   # conservative cols / sec used for fair spark spacing

DAS_DELAY = 0.14
ARR_INTERVAL = 0.052
MAX_SIM_STEP = 0.025
DEATH_ANIM_DURATION = 0.62
RESTART_COOLDOWN = 0.28

# Hardware-uniform colors (pure R, pure G, pure B, and G+B Cyan — zero R+G yellow)
SPARK_HEAD_RGB: RGB = (0, 255, 0)
SPARK_TAIL_RGB: RGB = (0, 68, 0)
HAZARD_HEAD_RGB: RGB = (255, 0, 0)
HAZARD_TAIL_RGB: RGB = (72, 0, 0)
BONUS_HEAD_RGB: RGB = (0, 255, 235)
BONUS_TAIL_RGB: RGB = (0, 72, 84)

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


def _quantize_row(y: float) -> int:
    return math.floor(y + 0.5)


@dataclass
class FallingItem:
    x: int
    y: float
    speed: float
    kind: ItemKind


@dataclass
class FloorFlash:
    x: int
    rgb: RGB
    life: float  # 1.0 -> 0.0


class FallingCatcherGame:
    """Pure state machine & renderer for 17x7 Falling Catcher."""

    def __init__(
        self,
        rng: random.Random | None = None,
        on_sound: Callable[[str], None] | None = None,
    ) -> None:
        self._rng = rng or random.Random()
        self._on_sound = on_sound
        self._lock = threading.RLock()
        self.best_score = 0
        self.reset()

    def _emit_sound(self, name: str) -> None:
        if self._on_sound is not None:
            self._on_sound(name)

    def reset(self) -> None:
        with self._lock:
            # States: "READY" | "PLAYING" | "DYING" | "GAME_OVER"
            self.state = "READY"
            self.score = 0
            self.is_new_best = False
            self.lives = MAX_LIVES
            self.paddle_x = (WIDTH - PADDLE_WIDTH) // 2  # 7 (covers cols 7, 8, 9)
            self.items: list[FallingItem] = []
            self.flashes: list[FloorFlash] = []

            self.spawn_timer = 0.25
            self.state_timer = 0.0
            self.anim_clock = 0.0
            self.catch_flash_timer = 0.0
            self.damage_flash_timer = 0.0

            self._sparks_spawned = 0
            self._hazards_in_a_row = 0
            self._last_spark_x = self.paddle_x + 1
            self._since_last_spark = 1.0

            # Continuous button-hold auto-shift (DAS)
            self._das_dir = 0
            self._das_timer = 0.0

    @property
    def fall_speed(self) -> float:
        return min(MAX_FALL_SPEED, BASE_FALL_SPEED + self.score * FALL_ACCEL_PER_PT)

    @property
    def spawn_interval(self) -> float:
        return max(
            MIN_SPAWN_INTERVAL,
            BASE_SPAWN_INTERVAL - self.score * SPAWN_ACCEL_PER_PT,
        )

    def paddle_covers(self, col: int) -> bool:
        return self.paddle_x <= col < self.paddle_x + PADDLE_WIDTH

    # --- Player Input ---

    def _step_paddle(self, delta: int, sounds: list[str]) -> bool:
        target = max(0, min(WIDTH - PADDLE_WIDTH, self.paddle_x + delta))
        if target == self.paddle_x:
            return False
        self.paddle_x = target
        self._check_paddle_row_collisions(sounds)
        return True

    def move_left(self) -> bool:
        """Slide paddle 1 pixel left (or start/retry from READY/GAME_OVER)."""
        sounds: list[str] = []
        moved = False
        with self._lock:
            if self.state == "READY":
                self.state = "PLAYING"
                self._step_paddle(-1, sounds)
                sounds.append("start")
                moved = True
            elif self.state == "PLAYING":
                moved = self._step_paddle(-1, sounds)
                self._das_dir = -1
                self._das_timer = DAS_DELAY
            elif self.state == "GAME_OVER" and self.state_timer >= RESTART_COOLDOWN:
                self.reset()
                sounds.append("ready")
                moved = True

        for name in sounds:
            self._emit_sound(name)
        return moved

    def move_right(self) -> bool:
        """Slide paddle 1 pixel right (or start/retry from READY/GAME_OVER)."""
        sounds: list[str] = []
        moved = False
        with self._lock:
            if self.state == "READY":
                self.state = "PLAYING"
                self._step_paddle(1, sounds)
                sounds.append("start")
                moved = True
            elif self.state == "PLAYING":
                moved = self._step_paddle(1, sounds)
                self._das_dir = 1
                self._das_timer = DAS_DELAY
            elif self.state == "GAME_OVER" and self.state_timer >= RESTART_COOLDOWN:
                self.reset()
                sounds.append("ready")
                moved = True

        for name in sounds:
            self._emit_sound(name)
        return moved

    def press_a(self) -> None:
        """Button A: Restart on GAME_OVER, start on READY, or slide left in PLAYING."""
        sound: str | None = None
        with self._lock:
            if self.state == "GAME_OVER" and self.state_timer >= RESTART_COOLDOWN:
                self.reset()
                sound = "ready"
            elif self.state == "READY":
                self.state = "PLAYING"
                sound = "start"
            elif self.state == "PLAYING":
                self.move_left()
                return

        if sound is not None:
            self._emit_sound(sound)

    def sync_held_inputs(self, *, left: bool, right: bool) -> None:
        with self._lock:
            desired = (-1 if left else 0) + (1 if right else 0)
            if desired == 0 or self.state != "PLAYING":
                self._das_dir = 0
                self._das_timer = 0.0
            elif desired != self._das_dir:
                self._das_dir = desired
                self._das_timer = DAS_DELAY

    # --- Spawning & Collision Logic ---

    def _choose_next_kind(self) -> ItemKind:
        # Guarantee regular sparks so the player is never starved of points
        if self._hazards_in_a_row >= 2 or (self._sparks_spawned == 0 and not self.items):
            kind: ItemKind = "spark"
        else:
            hazard_prob = min(0.45, 0.22 + 0.006 * self.score)
            if self._rng.random() < hazard_prob:
                kind = "hazard"
            elif (
                self._sparks_spawned > 0
                and self._sparks_spawned % 10 == 0
                and (self.lives < MAX_LIVES or self._rng.random() < 0.5)
            ):
                kind = "bonus"
            else:
                kind = "spark"
        return kind

    def _spawn_entity(self) -> None:
        kind = self._choose_next_kind()
        base_v = self.fall_speed
        speed = base_v * (1.12 if kind == "bonus" else 1.0)

        # Avoid stacking directly onto another item still near the top (y < 2.2)
        near_top_cols = {it.x for it in self.items if it.y < 2.2}

        if kind == "hazard":
            # Never drop a red hazard right next to a recently spawned spark/bonus
            protected = {
                it.x + dx
                for it in self.items
                if it.kind != "hazard" and it.y < 2.6
                for dx in (-2, -1, 0, 1, 2)
            }
            candidates = [
                x
                for x in range(WIDTH)
                if x not in near_top_cols and x not in protected
            ]
            if not candidates:
                # Fall back to a spark if sky is too crowded for a fair hazard
                kind = "spark"
                speed = base_v

        if kind != "hazard":
            # Keep consecutive sparks horizontally reachable!
            hazard_zones = {
                it.x + dx
                for it in self.items
                if it.kind == "hazard" and it.y < 2.6
                for dx in (-1, 0, 1)
            }
            max_dx = max(4, int(self._since_last_spark * PADDLE_REACH_SPEED) + 2)
            candidates = [
                x
                for x in range(WIDTH)
                if x not in near_top_cols
                and x not in hazard_zones
                and abs(x - self._last_spark_x) <= max_dx
            ]
            if not candidates:
                candidates = [x for x in range(WIDTH) if x not in near_top_cols]
            if not candidates:
                return

        col = self._rng.choice(candidates)
        self.items.append(FallingItem(x=col, y=0.0, speed=speed, kind=kind))

        if kind == "hazard":
            self._hazards_in_a_row += 1
        else:
            self._hazards_in_a_row = 0
            self._sparks_spawned += 1
            if kind == "spark":
                self._last_spark_x = col
                self._since_last_spark = 0.0

    def _apply_damage(self, col: int, sounds: list[str]) -> None:
        self.lives -= 1
        self.damage_flash_timer = 0.24
        self.flashes.append(FloorFlash(x=col, rgb=(255, 0, 0), life=1.0))
        if self.lives <= 0:
            self.lives = 0
            self.state = "DYING"
            self.state_timer = 0.0
            self._das_dir = 0
            sounds.append("game_over")
        else:
            sounds.append("damage")

    def _resolve_catch(self, item: FallingItem, sounds: list[str]) -> None:
        if item.kind == "hazard":
            self._apply_damage(item.x, sounds)
            return

        points = 3 if item.kind == "bonus" else 1
        self.score += points
        if self.score > self.best_score:
            self.best_score = self.score
            self.is_new_best = True

        self.catch_flash_timer = 0.14
        if item.kind == "bonus":
            self.lives = min(MAX_LIVES, self.lives + 1)
            self.flashes.append(FloorFlash(x=item.x, rgb=BONUS_HEAD_RGB, life=1.0))
            sounds.append("bonus")
        else:
            self.flashes.append(FloorFlash(x=item.x, rgb=(0, 255, 160), life=1.0))
            sounds.append("catch")

    def _check_paddle_row_collisions(self, sounds: list[str]) -> None:
        remaining: list[FallingItem] = []
        for item in self.items:
            if self.state != "PLAYING":
                remaining.append(item)
                continue
            if _quantize_row(item.y) == PADDLE_ROW and self.paddle_covers(item.x):
                self._resolve_catch(item, sounds)
            else:
                remaining.append(item)
        self.items = remaining

    # --- Simulation Step ---

    def update(self, dt: float) -> None:
        if dt <= 0.0:
            return

        sounds: list[str] = []
        with self._lock:
            self.anim_clock += dt

            if self.state == "READY":
                return

            if self.state == "DYING":
                self.state_timer += dt
                if self.state_timer >= DEATH_ANIM_DURATION:
                    self.state = "GAME_OVER"
                    self.state_timer = 0.0
                    if self.is_new_best and self.score > 0:
                        sounds.append("new_best")
            elif self.state == "GAME_OVER":
                self.state_timer += dt
                return
            elif self.state == "PLAYING":
                rem = dt
                while rem > 1e-9 and self.state == "PLAYING":
                    step = min(MAX_SIM_STEP, rem)
                    rem -= step
                    self._step_playing(step, sounds)

        for name in sounds:
            self._emit_sound(name)

    def _step_playing(self, dt: float, sounds: list[str]) -> None:
        self._since_last_spark += dt
        if self.catch_flash_timer > 0.0:
            self.catch_flash_timer = max(0.0, self.catch_flash_timer - dt)
        if self.damage_flash_timer > 0.0:
            self.damage_flash_timer = max(0.0, self.damage_flash_timer - dt)

        # 1. Continuous paddle hold auto-repeat (DAS)
        if self._das_dir != 0:
            self._das_timer -= dt
            while self._das_timer <= 0.0 and self.state == "PLAYING":
                self._das_timer += ARR_INTERVAL
                if not self._step_paddle(self._das_dir, sounds):
                    break

        if self.state != "PLAYING":
            return

        # 2. Fade floor impact / catch sparks
        self.flashes = [
            FloorFlash(x=f.x, rgb=f.rgb, life=f.life - dt * 4.5)
            for f in self.flashes
            if f.life - dt * 4.5 > 0.0
        ]

        # 3. Spawn new falling items
        self.spawn_timer -= dt
        while self.spawn_timer <= 0.0:
            self._spawn_entity()
            self.spawn_timer += self.spawn_interval

        # 4. Advance falling items & resolve catches / misses
        survivors: list[FallingItem] = []
        for item in self.items:
            item.y += item.speed * dt
            if self.state != "PLAYING":
                survivors.append(item)
                continue

            row = _quantize_row(item.y)
            if row == PADDLE_ROW and self.paddle_covers(item.x):
                self._resolve_catch(item, sounds)
            elif item.y >= PADDLE_ROW + 0.48:
                # Fell past the bottom row un-caught
                if item.kind == "spark":
                    self._apply_damage(item.x, sounds)
            else:
                survivors.append(item)
        self.items = survivors

    # --- Rendering onto UnicornHATMini (17x7 landscape grid) ---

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

    def _render_items(self, uhm: UnicornHATMini) -> None:
        for item in self.items:
            row = _quantize_row(item.y)
            if item.kind == "spark":
                head_rgb, tail_rgb = SPARK_HEAD_RGB, SPARK_TAIL_RGB
            elif item.kind == "hazard":
                head_rgb, tail_rgb = HAZARD_HEAD_RGB, HAZARD_TAIL_RGB
            else:
                pulse = 0.75 + 0.25 * math.sin(self.anim_clock * 14.0)
                head_rgb = (0, 255, int(round(235 * pulse)))
                tail_rgb = BONUS_TAIL_RGB

            if 0 <= row - 1 < HEIGHT:
                uhm.set_pixel(item.x, row - 1, *tail_rgb)
            if 0 <= row < HEIGHT:
                uhm.set_pixel(item.x, row, *head_rgb)

    def _render_paddle(self, uhm: UnicornHATMini) -> None:
        if self.damage_flash_timer > 0.0:
            for dx in range(PADDLE_WIDTH):
                uhm.set_pixel(self.paddle_x + dx, PADDLE_ROW, 255, 0, 90)
            return

        if self.catch_flash_timer > 0.0:
            for dx in range(PADDLE_WIDTH):
                uhm.set_pixel(self.paddle_x + dx, PADDLE_ROW, 0, 255, 225)
            return

        # Encode remaining shields (3 -> 1) across the 3-pixel paddle!
        if self.lives >= 3:
            colors: tuple[RGB, RGB, RGB] = (
                (0, 95, 255),
                (0, 225, 255),
                (0, 95, 255),
            )
        elif self.lives == 2:
            colors = (
                (0, 130, 255),
                (0, 215, 255),
                (0, 0, 72),
            )
        else:
            pulse = 0.55 + 0.45 * abs(math.sin(self.anim_clock * 9.0))
            core: RGB = (int(round(190 * pulse)), 0, 255)
            colors = ((0, 0, 68), core, (0, 0, 68))

        for dx, rgb in enumerate(colors):
            uhm.set_pixel(self.paddle_x + dx, PADDLE_ROW, *rgb)

    def _render_ready(self, uhm: UnicornHATMini) -> None:
        # Falling demo spark preview hovering above the centered paddle
        bob_row = 1 + int(0.5 + 0.5 * math.sin(self.anim_clock * 4.5))
        cx = self.paddle_x + 1
        uhm.set_pixel(cx, bob_row, *SPARK_HEAD_RGB)
        if bob_row > 0:
            uhm.set_pixel(cx, bob_row - 1, *SPARK_TAIL_RGB)
        self._render_paddle(uhm)

    def _render_dying(self, uhm: UnicornHATMini) -> None:
        # Expanding crimson shockwave outward from the paddle along the bottom rows
        progress = min(1.0, self.state_timer / DEATH_ANIM_DURATION)
        center = self.paddle_x + 1
        radius = progress * WIDTH * 0.75
        for x in range(WIDTH):
            dist = abs(x - center)
            if dist <= radius:
                fade = max(0.18, 1.0 - dist / max(1.0, radius + 1.0)) * (1.0 - 0.4 * progress)
                v = int(round(255 * fade))
                uhm.set_pixel(x, PADDLE_ROW, v, 0, 0)
                if dist <= radius * 0.6:
                    uhm.set_pixel(x, PADDLE_ROW - 1, v // 2, 0, 0)

    def _render_game_over(self, uhm: UnicornHATMini) -> None:
        if self.score < 100:
            for y in range(HEIGHT):
                if self.is_new_best and self.score > 0:
                    hue = (y / HEIGHT + self.state_timer * 0.65) % 1.0
                    r, g, b = [int(round(c * 255)) for c in colorsys.hsv_to_rgb(hue, 0.9, 0.9)]
                else:
                    pulse = 0.45 + 0.35 * math.sin(self.state_timer * 3.5 + y * 0.7)
                    base = (0, 220, 0) if y % 2 == 0 else (0, 80, 255)
                    r = int(round(base[0] * pulse))
                    g = int(round(base[1] * pulse))
                    b = int(round(base[2] * pulse))
                uhm.set_pixel(1, y, r, g, b)
                uhm.set_pixel(WIDTH - 2, y, r, g, b)

            digits = f"{self.score:02d}"
            if self.is_new_best and self.score > 0:
                lead_rgb = (0, 95, 85) if self.score < 10 else (0, 255, 220)
                ones_rgb = (0, 255, 220)
            else:
                lead_rgb = (0, 42, 95) if self.score < 10 else (0, 175, 255)
                ones_rgb = (0, 215, 255)
            self._draw_glyph(uhm, digits[0], 5, 1, lead_rgb)
            self._draw_glyph(uhm, digits[1], 9, 1, ones_rgb)
        else:
            capped = min(999, self.score)
            digits = f"{capped:03d}"
            main_rgb = (0, 255, 220) if self.is_new_best else (0, 200, 255)
            self._draw_glyph(uhm, digits[0], 3, 1, main_rgb)
            self._draw_glyph(uhm, digits[1], 7, 1, main_rgb)
            self._draw_glyph(uhm, digits[2], 11, 1, main_rgb)

    def render(self, uhm: UnicornHATMini) -> None:
        with self._lock:
            uhm.clear()
            if self.state == "GAME_OVER":
                self._render_game_over(uhm)
                return
            if self.state == "DYING":
                self._render_dying(uhm)
                return
            if self.state == "READY":
                self._render_ready(uhm)
                return

            for flash in self.flashes:
                s = max(0.0, min(1.0, flash.life))
                uhm.set_pixel(
                    flash.x,
                    PADDLE_ROW - 1,
                    int(round(flash.rgb[0] * s * 0.6)),
                    int(round(flash.rgb[1] * s * 0.6)),
                    int(round(flash.rgb[2] * s * 0.6)),
                )

            self._render_items(uhm)
            self._render_paddle(uhm)


def build_sound_bank() -> SoundBank:
    """Create the retro arcade SoundBank for Falling Catcher."""
    return SoundBank(
        {
            "start": make_wav(440.0, 660.0, duration=0.06, volume=0.24, waveform="synth"),
            "catch": make_sequence(
                [(659.25, 0.04), (987.77, 0.075)],
                gap=0.004,
                volume=0.28,
                waveform="synth",
            ),
            "bonus": make_sequence(
                [(587.33, 0.04), (880.0, 0.04), (1174.66, 0.09)],
                gap=0.005,
                volume=0.30,
                waveform="synth",
            ),
            "damage": make_sequence(
                [(240.0, 130.0, 0.08), (130.0, 92.0, 0.11)],
                gap=0.005,
                volume=0.32,
                waveform="square",
            ),
            "game_over": make_sequence(
                [(293.66, 196.0, 0.09), (196.0, 130.81, 0.11), (130.81, 73.42, 0.18)],
                gap=0.006,
                volume=0.34,
                waveform="square",
            ),
            "new_best": make_sequence(
                [(523.25, 0.055), (659.25, 0.055), (783.99, 0.055), (1046.50, 0.14)],
                gap=0.008,
                volume=0.30,
                waveform="synth",
            ),
            "ready": make_wav(523.25, 783.99, duration=0.06, volume=0.24, waveform="synth"),
        }
    )


def main() -> None:
    uhm = create_display(rotation=0)  # Standard 17x7 landscape arena
    pacer = DisplayPacer(uhm)

    sfx = build_sound_bank()
    game = FallingCatcherGame(on_sound=sfx.play)

    button_a = Button(PIN_A)
    button_b = Button(PIN_B)
    button_x = Button(PIN_X)
    button_y = Button(PIN_Y)

    button_b.when_pressed = game.move_left
    button_y.when_pressed = game.move_right
    button_a.when_pressed = game.press_a
    button_x.when_pressed = game.move_right

    print(
        f"Falling Catcher (17x7) running! [audio: {sfx.backend}]\n"
        "  [B / Left]  Slide Left    |  [Y / Right] Slide Right\n"
        "  [A]         Start/Restart |  Catch Green & Cyan, dodge Red!\n"
        "  Press Esc or Ctrl+C to quit."
    )

    last_t = time.monotonic()
    try:
        while True:
            now = time.monotonic()
            dt = min(0.05, now - last_t)
            last_t = now

            game.sync_held_inputs(
                left=button_b.is_pressed or button_a.is_pressed,
                right=button_y.is_pressed or button_x.is_pressed,
            )
            game.update(dt)
            game.render(uhm)
            pacer.sync(now)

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
