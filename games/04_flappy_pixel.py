#!/usr/bin/env python3
"""Game 04: Flappy Pixel — Unicorn HAT Mini Edition.

Guide a bright golden pixel across the 17x7 landscape corridor by tapping any
button to flap through scrolling vertical pipe gaps.

Uses float gravity and velocity quantized cleanly onto a 7-pixel-tall vertical
axis, with velocity-tinted bird glow, kinetic wing puffs, tier-shifting pipe
palettes, and synthesized arcade SFX.

Controls:
  Any Button (A / B / X / Y — or W/S/Arrows in simulator) : Flap / Start / Retry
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
BIRD_X = 3

# Float physics tuned for a 7-pixel vertical corridor (rows 0..6)
# Single-tap rise = (-5.55)^2 / (2 * 16.0) = 0.963 rows (~1 LED row per tap),
# guaranteeing taps from the bottom LED of even a 2-pixel gap never clip the top lip!
GRAVITY = 16.0          # rows / sec^2 downward acceleration
FLAP_VELOCITY = -5.55   # rows / sec upward impulse
MAX_FALL_SPEED = 7.6    # rows / sec terminal dive speed
FLOOR_CRASH_Y = 6.45    # falling past bottom of row 6 triggers ground crash
MAX_PHYSICS_STEP = 0.025


def _quantize(value: float) -> int:
    """Uniform 1.0-wide quantization (avoids banker's rounding asymmetry on .5)."""
    return math.floor(value + 0.5)

# Pipe scrolling & spacing progression
BASE_SCROLL_SPEED = 5.2
MAX_SCROLL_SPEED = 8.6
SPEED_PER_POINT = 0.14
FIRST_PIPE_X = 14.0

DEATH_ANIM_DURATION = 0.55
RESTART_COOLDOWN = 0.25

# Pipe color tiers (cycles every 10 points): (shaft_rgb, lip_rgb)
PIPE_TIERS: tuple[tuple[tuple[int, int, int], tuple[int, int, int]], ...] = (
    ((20, 150, 58), (65, 255, 115)),   # 00-09: Classic Arcade Emerald
    ((18, 125, 180), (70, 235, 255)),  # 10-19: Cyber Cyan
    ((185, 70, 32), (255, 165, 55)),   # 20-29: Sunset Coral
    ((140, 35, 185), (245, 95, 255)),  # 30+  : Neon Amethyst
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


@dataclass
class Pipe:
    x: float
    gap_top: int
    gap_size: int
    scored: bool = False

    def blocks_row(self, row: int) -> bool:
        return not (self.gap_top <= row < self.gap_top + self.gap_size)


@dataclass
class WingPuff:
    x: float
    y: int
    life: float  # Counts down from 1.0 -> 0.0


class FlappyPixelGame:
    """Pure state machine & renderer for 17x7 Flappy Pixel."""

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
            self.state = "READY"  # "READY" | "PLAYING" | "DYING" | "GAME_OVER"
            self.score = 0
            self.is_new_best = False
            self.bird_y = 3.0
            self.bird_vy = 0.0
            self.hover_time = 0.0
            self.state_timer = 0.0
            self.score_flash_timer = 0.0
            self.crash_row = 3
            self._last_gap_center = 3.0
            self._pipes_spawned = 1
            self.pipes: list[Pipe] = [Pipe(x=FIRST_PIPE_X, gap_top=2, gap_size=3)]
            self.puffs: list[WingPuff] = []

    @property
    def scroll_speed(self) -> float:
        return min(MAX_SCROLL_SPEED, BASE_SCROLL_SPEED + self.score * SPEED_PER_POINT)

    @property
    def bird_row(self) -> int:
        return max(0, min(HEIGHT - 1, _quantize(self.bird_y)))

    # --- Player Input ---

    def flap(self) -> None:
        """Handle any button press: start & flap, flap mid-flight, or retry after game over."""
        sound_to_play: str | None = None
        with self._lock:
            if self.state == "READY":
                self.state = "PLAYING"
                self.bird_vy = FLAP_VELOCITY
                self._spawn_puff()
                sound_to_play = "flap"
            elif self.state == "PLAYING":
                self.bird_vy = FLAP_VELOCITY
                self._spawn_puff()
                sound_to_play = "flap"
            elif self.state == "GAME_OVER" and self.state_timer >= RESTART_COOLDOWN:
                self.reset()
                sound_to_play = "ready"

        if sound_to_play is not None:
            self._emit_sound(sound_to_play)

    def _spawn_puff(self) -> None:
        if BIRD_X - 1 >= 0:
            self.puffs.append(WingPuff(x=float(BIRD_X - 1), y=self.bird_row, life=1.0))
            if len(self.puffs) > 4:
                self.puffs = self.puffs[-4:]

    # --- Pipe Generation ---

    def _target_pipe_spacing(self) -> float:
        return max(5.6, 6.6 - 0.04 * self.score)

    def _spawn_next_pipe(self, spawn_x: float) -> None:
        """Spawn a fair vertical wall gap reachable from the previous pipe's center."""
        # Keep 3-pixel gaps early on; blend in tight 2-pixel gaps as score climbs
        if self._pipes_spawned < 6:
            gap_size = 3
        else:
            tight_chance = min(0.55, 0.12 + 0.025 * (self._pipes_spawned - 6))
            gap_size = 2 if self._rng.random() < tight_chance else 3

        # Always keep >= 1 wall pixel at top (y=0) and >= 1 wall pixel at bottom (y=6)
        min_top = 1
        max_top = HEIGHT - 1 - gap_size  # 3 when gap_size==3, 4 when gap_size==2

        max_center_delta = 1.5 if gap_size == 2 else 2.0
        candidates = [
            top
            for top in range(min_top, max_top + 1)
            if abs((top + 0.5 * (gap_size - 1)) - self._last_gap_center) <= max_center_delta
        ]
        if not candidates:
            candidates = list(range(min_top, max_top + 1))

        gap_top = self._rng.choice(candidates)
        self._last_gap_center = gap_top + 0.5 * (gap_size - 1)
        self._pipes_spawned += 1
        self.pipes.append(Pipe(x=spawn_x, gap_top=gap_top, gap_size=gap_size))

    # --- Simulation Step ---

    def update(self, dt: float) -> None:
        if dt <= 0.0:
            return

        sounds: list[str] = []
        with self._lock:
            if self.state == "READY":
                self.hover_time += dt
                self.bird_y = 3.0 + 0.62 * math.sin(self.hover_time * 4.2)
                return

            if self.state == "DYING":
                self.state_timer += dt
                self.bird_vy = min(MAX_FALL_SPEED, self.bird_vy + GRAVITY * 1.4 * dt)
                self.bird_y = min(float(HEIGHT - 1), self.bird_y + self.bird_vy * dt)
                if self.state_timer >= DEATH_ANIM_DURATION:
                    self.state = "GAME_OVER"
                    self.state_timer = 0.0
                    if self.is_new_best and self.score > 0:
                        sounds.append("new_best")
                # Emit any end-of-death fanfare outside lock below
            elif self.state == "GAME_OVER":
                self.state_timer += dt
                return
            elif self.state == "PLAYING":
                remaining = dt
                while remaining > 1e-9 and self.state == "PLAYING":
                    step = min(MAX_PHYSICS_STEP, remaining)
                    remaining -= step
                    self._step_playing(step, sounds)

        for name in sounds:
            self._emit_sound(name)

    def _step_playing(self, dt: float, sounds: list[str]) -> None:
        if self.score_flash_timer > 0.0:
            self.score_flash_timer = max(0.0, self.score_flash_timer - dt)

        speed = self.scroll_speed

        # 1. Bird vertical float integration
        self.bird_vy = min(MAX_FALL_SPEED, self.bird_vy + GRAVITY * dt)
        self.bird_y += self.bird_vy * dt

        # Soft ceiling clamp at y=0 (pipes still block row 0, so you can't fly over them)
        if self.bird_y < 0.0:
            self.bird_y = 0.0
            if self.bird_vy < 0.0:
                self.bird_vy = 0.0

        # 2. Drift & fade kinetic wing puffs
        next_puffs: list[WingPuff] = []
        for puff in self.puffs:
            puff.x -= speed * 0.85 * dt
            puff.life -= dt * 4.2
            if puff.life > 0.0 and puff.x >= -0.4:
                next_puffs.append(puff)
        self.puffs = next_puffs

        # 3. Advance pipes & spawn upcoming obstacles
        for pipe in self.pipes:
            pipe.x -= speed * dt

        self.pipes = [p for p in self.pipes if _quantize(p.x) >= -1]

        spacing = self._target_pipe_spacing()
        if not self.pipes:
            self._spawn_next_pipe(float(WIDTH))
        else:
            rightmost_x = max(p.x for p in self.pipes)
            while rightmost_x <= WIDTH - 1:
                rightmost_x += spacing
                self._spawn_next_pipe(rightmost_x)

        # 4. Floor crash check
        if self.bird_y >= FLOOR_CRASH_Y:
            self._trigger_crash(HEIGHT - 1, sounds)
            return

        # 5. Pipe collision (1:1 match with quantized LED coordinates) & scoring
        row = self.bird_row
        for pipe in self.pipes:
            col = _quantize(pipe.x)
            if col == BIRD_X and pipe.blocks_row(row):
                self._trigger_crash(row, sounds)
                return
            if not pipe.scored and col < BIRD_X:
                pipe.scored = True
                self.score += 1
                self.score_flash_timer = 0.22
                if self.score > self.best_score:
                    self.best_score = self.score
                    self.is_new_best = True
                sounds.append("score")

    def _trigger_crash(self, row: int, sounds: list[str]) -> None:
        self.state = "DYING"
        self.state_timer = 0.0
        self.crash_row = row
        self.bird_y = min(float(HEIGHT - 1), max(0.0, self.bird_y))
        self.bird_vy = max(1.5, self.bird_vy)
        self.puffs.clear()
        sounds.append("crash")

    # --- Rendering onto UnicornHATMini (17x7 landscape grid) ---

    def _draw_glyph(
        self,
        uhm: UnicornHATMini,
        char: str,
        ox: int,
        oy: int,
        color: tuple[int, int, int],
    ) -> None:
        rows = GLYPHS_3X5.get(char)
        if rows is None:
            return
        r, g, b = color
        for dy, mask in enumerate(rows):
            for dx in range(3):
                if mask & (1 << (2 - dx)):
                    uhm.set_pixel(ox + dx, oy + dy, r, g, b)

    def _pipe_colors(self) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
        tier_idx = min(len(PIPE_TIERS) - 1, self.score // 10)
        return PIPE_TIERS[tier_idx]

    def _render_pipes(self, uhm: UnicornHATMini) -> None:
        shaft_rgb, lip_rgb = self._pipe_colors()
        latest_scored: Pipe | None = None
        if self.score_flash_timer > 0.0:
            scored_pipes = [p for p in self.pipes if p.scored]
            if scored_pipes:
                latest_scored = max(scored_pipes, key=lambda p: p.x)

        for pipe in self.pipes:
            col = _quantize(pipe.x)
            if not (0 <= col < WIDTH):
                continue
            active_lip = (255, 225, 95) if pipe is latest_scored else lip_rgb
            top_lip = pipe.gap_top - 1
            bot_lip = pipe.gap_top + pipe.gap_size
            for y in range(HEIGHT):
                if not pipe.blocks_row(y):
                    continue
                color = active_lip if (y == top_lip or y == bot_lip) else shaft_rgb
                uhm.set_pixel(col, y, *color)

    def _bird_color(self) -> tuple[int, int, int]:
        if self.bird_vy < -1.5:
            return (255, 245, 155)  # Ascending: bright white-gold
        if self.bird_vy <= 2.2:
            return (255, 205, 25)   # Hover / apex: vivid canary gold
        return (255, 135, 20)       # Diving: warm tangerine

    def render(self, uhm: UnicornHATMini) -> None:
        with self._lock:
            uhm.clear()

            if self.state == "GAME_OVER":
                self._render_game_over(uhm)
                return

            self._render_pipes(uhm)

            if self.state == "READY":
                # Subtle wing-prompt pulse behind the hovering bird
                pulse = 0.5 + 0.5 * math.sin(self.hover_time * 7.0)
                wing_v = int(30 + 65 * pulse)
                row = self.bird_row
                uhm.set_pixel(BIRD_X - 1, row, wing_v, int(wing_v * 0.7), 10)
                uhm.set_pixel(BIRD_X, row, 255, 215, 45)
                return

            if self.state == "PLAYING":
                for puff in self.puffs:
                    px = _quantize(puff.x)
                    if 0 <= px < BIRD_X and 0 <= puff.y < HEIGHT:
                        intensity = max(0.0, min(1.0, puff.life))
                        uhm.set_pixel(
                            px,
                            puff.y,
                            int(120 * intensity),
                            int(75 * intensity),
                            int(18 * intensity),
                        )
                uhm.set_pixel(BIRD_X, self.bird_row, *self._bird_color())
                return

            if self.state == "DYING":
                # Brief collision spark + tumbling crimson bird
                if self.state_timer < 0.16 and 0 <= self.crash_row < HEIGHT:
                    uhm.set_pixel(BIRD_X, self.crash_row, 255, 255, 255)
                else:
                    uhm.set_pixel(BIRD_X, self.bird_row, 255, 50, 35)

    def _render_game_over(self, uhm: UnicornHATMini) -> None:
        # Decorative side pipe pillars on x=1 and x=15 when displaying 2-digit scores
        if self.score < 100:
            if self.is_new_best and self.score > 0:
                for y in range(HEIGHT):
                    if y in (2, 3, 4):
                        continue
                    hue = (y / HEIGHT + self.state_timer * 0.6) % 1.0
                    r, g, b = [int(c * 255) for c in colorsys.hsv_to_rgb(hue, 0.8, 0.9)]
                    uhm.set_pixel(1, y, r, g, b)
                    uhm.set_pixel(WIDTH - 2, y, r, g, b)
            else:
                pulse = 0.65 + 0.35 * math.sin(self.state_timer * 3.5)
                for y in (0, 1, 5, 6):
                    is_lip = y in (1, 5)
                    base = (55, 210, 95) if is_lip else (20, 120, 50)
                    rgb = tuple(int(c * pulse) for c in base)
                    uhm.set_pixel(1, y, *rgb)  # type: ignore[arg-type]
                    uhm.set_pixel(WIDTH - 2, y, *rgb)  # type: ignore[arg-type]

            digits = f"{self.score:02d}"
            if self.is_new_best and self.score > 0:
                lead_rgb = (110, 90, 25) if self.score < 10 else (255, 215, 45)
                ones_rgb = (255, 235, 95)
            else:
                lead_rgb = (45, 55, 72) if self.score < 10 else (210, 230, 255)
                ones_rgb = (240, 248, 255)
            self._draw_glyph(uhm, digits[0], 5, 1, lead_rgb)
            self._draw_glyph(uhm, digits[1], 9, 1, ones_rgb)
        else:
            capped = min(999, self.score)
            digits = f"{capped:03d}"
            main_rgb = (255, 220, 55) if self.is_new_best else (235, 245, 255)
            self._draw_glyph(uhm, digits[0], 3, 1, main_rgb)
            self._draw_glyph(uhm, digits[1], 7, 1, main_rgb)
            self._draw_glyph(uhm, digits[2], 11, 1, main_rgb)


def build_sound_bank() -> SoundBank:
    """Create the retro arcade SoundBank for Flappy Pixel."""
    return SoundBank(
        {
            "flap": make_wav(360, 740, duration=0.065, volume=0.28, waveform="triangle"),
            "score": make_sequence(
                [(987.77, 0.055), (1318.51, 0.11)],
                gap=0.006,
                volume=0.30,
                waveform="synth",
            ),
            "new_best": make_sequence(
                [(523.25, 0.055), (659.25, 0.055), (783.99, 0.055), (1046.50, 0.14)],
                gap=0.008,
                volume=0.30,
                waveform="synth",
            ),
            "crash": make_sequence(
                [(180.0, 95.0, 0.08), (220.0, 72.0, 0.16)],
                gap=0.005,
                volume=0.34,
                waveform="square",
            ),
            "ready": make_wav(523.25, 783.99, duration=0.06, volume=0.24, waveform="synth"),
        }
    )


def main() -> None:
    uhm = create_display(rotation=0)  # Standard 17x7 landscape corridor
    pacer = DisplayPacer(uhm)

    sfx = build_sound_bank()
    game = FlappyPixelGame(on_sound=sfx.play)

    button_a = Button(PIN_A)
    button_b = Button(PIN_B)
    button_x = Button(PIN_X)
    button_y = Button(PIN_Y)

    for btn in (button_a, button_b, button_x, button_y):
        btn.when_pressed = game.flap

    print(
        f"Flappy Pixel (17x7) running! [audio: {sfx.backend}]\n"
        "  [A / B / X / Y] Tap any button to flap through the pipe gaps!\n"
        "  Press Esc or Ctrl+C to quit."
    )

    last_t = time.monotonic()
    try:
        while True:
            now = time.monotonic()
            dt = min(0.05, now - last_t)
            last_t = now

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
