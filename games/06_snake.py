#!/usr/bin/env python3
"""Game 06: Gradient Snake — Unicorn HAT Mini Edition.

Classic growing snake across all 119 cells of the 17x7 RGB matrix, rendered
with a continuous head-to-tail HSV color & brightness gradient (Mint Head ->
Emerald -> Cyan -> Cobalt -> Violet Tail) so the body path stays readable even
when tightly coiled.

Supports both control schemes from GAMES.md:
  1. 4-Button Cardinal Mode (default — matches keyboard Arrows & 2-thumb play):
       Button A (Pin 5  / Left Arrow, A, W)  : Move Left
       Button B (Pin 6  / Right Arrow, B, S) : Move Right
       Button X (Pin 16 / Up Arrow, X)       : Move Up
       Button Y (Pin 24 / Down Arrow, Y)     : Move Down

  2. 2-Button Relative Mode (`--relative` CLI flag):
       Button A (Top-Left)  : Turn Left  (90 deg counter-clockwise)
       Button X (Top-Right) : Turn Right (90 deg clockwise)
"""

from __future__ import annotations

import argparse
import colorsys
import math
import random
import sys
import threading
import time
from collections import deque
from collections.abc import Callable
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
MAX_LENGTH = WIDTH * HEIGHT  # 119 cells

ControlMode = Literal["cardinal", "relative"]
Coord = tuple[int, int]
RGB = tuple[int, int, int]

DIR_UP: Coord = (0, -1)
DIR_DOWN: Coord = (0, 1)
DIR_LEFT: Coord = (-1, 0)
DIR_RIGHT: Coord = (1, 0)

# Speed & animation tuning
BASE_STEP_INTERVAL = 0.20
MIN_STEP_INTERVAL = 0.088
SPEED_PER_APPLE = 0.0022
MAX_TURN_QUEUE = 2
GULP_SPEED = 18.0  # segments / sec traveled by food-gulp highlight
DEATH_ANIM_DURATION = 0.60
WIN_ANIM_DURATION = 1.35
RESTART_COOLDOWN = 0.28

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


def turn_ccw(direction: Coord) -> Coord:
    """Turn 90 degrees left (counter-clockwise in +x right, +y down coords)."""
    dx, dy = direction
    return (dy, -dx)


def turn_cw(direction: Coord) -> Coord:
    """Turn 90 degrees right (clockwise in +x right, +y down coords)."""
    dx, dy = direction
    return (-dy, dx)


def _is_opposite(a: Coord, b: Coord) -> bool:
    return a[0] == -b[0] and a[1] == -b[1]


def segment_gradient_rgb(index: int, length: int, gulp_boost: float = 0.0) -> RGB:
    """Compute crisp head-to-tail HSV trail color for `body[index]`.

    - Head (`index == 0`): Bright mint-white beacon so the head pops immediately.
    - Body (`1 .. length-1`): Smooth HSV sweep from Emerald (0.35) -> Cyan (0.50)
      -> Cobalt (0.63) -> Violet (0.78), with brightness tapering toward the tail
      so adjacent coiled segments remain distinct in both hue and luminance.
    """
    if index == 0:
        return (215, 255, 225)

    denom = max(1, length - 1)
    t = min(1.0, max(0.0, index / denom))
    hue = (0.35 + 0.43 * t - 0.05 * gulp_boost) % 1.0
    sat = max(0.75, 0.96 - 0.16 * gulp_boost)
    val = min(1.0, (0.94 - 0.56 * (t**0.9)) + 0.32 * gulp_boost)
    r, g, b = colorsys.hsv_to_rgb(hue, sat, val)
    return (int(round(r * 255)), int(round(g * 255)), int(round(b * 255)))


class SnakeGame:
    """Pure state machine & renderer for 17x7 Gradient Snake."""

    def __init__(
        self,
        rng: random.Random | None = None,
        on_sound: Callable[[str], None] | None = None,
        control_mode: ControlMode = "cardinal",
    ) -> None:
        if control_mode not in ("cardinal", "relative"):
            raise ValueError(f"Unsupported control_mode: {control_mode!r}")
        self._rng = rng or random.Random()
        self._on_sound = on_sound
        self._lock = threading.RLock()
        self.control_mode: ControlMode = control_mode
        self.best_score = 0
        self.reset()

    def _emit_sound(self, name: str) -> None:
        if self._on_sound is not None:
            self._on_sound(name)

    def reset(self) -> None:
        with self._lock:
            # States: "READY" | "PLAYING" | "DYING" | "WIN" | "GAME_OVER"
            self.state = "READY"
            self.score = 0
            self.is_new_best = False
            self.body: deque[Coord] = deque([(5, 3), (4, 3), (3, 3)])
            self.direction: Coord = DIR_RIGHT
            self._turn_queue: deque[Coord] = deque()
            self._gulp_positions: list[float] = []
            self.step_timer = 0.0
            self.state_timer = 0.0
            self.anim_clock = 0.0
            self.food: Coord | None = None
            self._spawn_food(avoid_immediate_front=True)

    @property
    def step_interval(self) -> float:
        return max(
            MIN_STEP_INTERVAL,
            BASE_STEP_INTERVAL - self.score * SPEED_PER_APPLE,
        )

    def _effective_direction(self) -> Coord:
        return self._turn_queue[-1] if self._turn_queue else self.direction

    def _spawn_food(self, *, avoid_immediate_front: bool = False) -> None:
        occupied = set(self.body)
        if avoid_immediate_front:
            hx, hy = self.body[0]
            occupied.add((hx + self.direction[0], hy + self.direction[1]))

        free = [
            (x, y)
            for y in range(HEIGHT)
            for x in range(WIDTH)
            if (x, y) not in occupied
        ]
        if not free and avoid_immediate_front:
            occupied = set(self.body)
            free = [
                (x, y)
                for y in range(HEIGHT)
                for x in range(WIDTH)
                if (x, y) not in occupied
            ]
        self.food = self._rng.choice(free) if free else None

    # --- Steering & Input ---

    def _queue_direction(self, target_dir: Coord) -> bool:
        if len(self._turn_queue) >= MAX_TURN_QUEUE:
            return False
        eff = self._effective_direction()
        if target_dir == eff or _is_opposite(target_dir, eff):
            return False
        self._turn_queue.append(target_dir)
        return True

    def steer_cardinal(self, target_dir: Coord) -> None:
        """Steer toward an absolute cardinal direction (`DIR_UP`, `DIR_DOWN`, etc.)."""
        sound: str | None = None
        with self._lock:
            if self.state == "READY":
                self.state = "PLAYING"
                self.step_timer = 0.0
                if not _is_opposite(target_dir, self.direction) and target_dir != self.direction:
                    self._turn_queue.append(target_dir)
                sound = "start"
            elif self.state == "PLAYING":
                if self._queue_direction(target_dir):
                    sound = "turn"
            elif self.state == "GAME_OVER" and self.state_timer >= RESTART_COOLDOWN:
                self.reset()
                sound = "ready"

        if sound is not None:
            self._emit_sound(sound)

    def turn_left(self) -> None:
        """Relative 90-degree counter-clockwise turn (`A` in 2-button mode)."""
        sound: str | None = None
        with self._lock:
            if self.state == "READY":
                self.state = "PLAYING"
                self.step_timer = 0.0
                sound = "start"
            elif self.state == "PLAYING":
                nxt = turn_ccw(self._effective_direction())
                if self._queue_direction(nxt):
                    sound = "turn"
            elif self.state == "GAME_OVER" and self.state_timer >= RESTART_COOLDOWN:
                self.reset()
                sound = "ready"

        if sound is not None:
            self._emit_sound(sound)

    def turn_right(self) -> None:
        """Relative 90-degree clockwise turn (`X` in 2-button mode)."""
        sound: str | None = None
        with self._lock:
            if self.state == "READY":
                self.state = "PLAYING"
                self.step_timer = 0.0
                sound = "start"
            elif self.state == "PLAYING":
                nxt = turn_cw(self._effective_direction())
                if self._queue_direction(nxt):
                    sound = "turn"
            elif self.state == "GAME_OVER" and self.state_timer >= RESTART_COOLDOWN:
                self.reset()
                sound = "ready"

        if sound is not None:
            self._emit_sound(sound)

    def press_a(self) -> None:
        if self.control_mode == "relative":
            self.turn_left()
        else:
            self.steer_cardinal(DIR_LEFT)

    def press_b(self) -> None:
        if self.control_mode == "relative":
            self.turn_left()
        else:
            self.steer_cardinal(DIR_RIGHT)

    def press_x(self) -> None:
        if self.control_mode == "relative":
            self.turn_right()
        else:
            self.steer_cardinal(DIR_UP)

    def press_y(self) -> None:
        if self.control_mode == "relative":
            self.turn_right()
        else:
            self.steer_cardinal(DIR_DOWN)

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
            elif self.state == "WIN":
                self.state_timer += dt
                if self.state_timer >= WIN_ANIM_DURATION:
                    self.state = "GAME_OVER"
                    self.state_timer = 0.0
            elif self.state == "GAME_OVER":
                self.state_timer += dt
                return
            elif self.state == "PLAYING":
                # Advance digestive gulp highlights down the snake's body
                if self._gulp_positions:
                    max_idx = float(len(self.body))
                    self._gulp_positions = [
                        pos + GULP_SPEED * dt
                        for pos in self._gulp_positions
                        if pos + GULP_SPEED * dt < max_idx
                    ]

                self.step_timer += dt
                while self.state == "PLAYING" and self.step_timer >= self.step_interval:
                    self.step_timer -= self.step_interval
                    self._step_grid(sounds)

        for name in sounds:
            self._emit_sound(name)

    def _step_grid(self, sounds: list[str]) -> None:
        if self._turn_queue:
            self.direction = self._turn_queue.popleft()

        hx, hy = self.body[0]
        nx = hx + self.direction[0]
        ny = hy + self.direction[1]

        # 1. Wall boundary collision
        if not (0 <= nx < WIDTH and 0 <= ny < HEIGHT):
            self._trigger_crash(sounds)
            return

        next_head: Coord = (nx, ny)
        eating = self.food is not None and next_head == self.food

        # 2. Tail vacates simultaneously when not growing (allows tight tail-chasing coils!)
        vacated_tail: Coord | None = None
        if not eating:
            vacated_tail = self.body.pop()

        # 3. Self-collision check against remaining body
        if next_head in self.body:
            if vacated_tail is not None:
                self.body.append(vacated_tail)
            self._trigger_crash(sounds)
            return

        # 4. Advance head
        self.body.appendleft(next_head)

        if eating:
            self.score += 1
            if self.score > self.best_score:
                self.best_score = self.score
                self.is_new_best = True
            self._gulp_positions.append(0.5)

            if len(self.body) >= MAX_LENGTH:
                self.food = None
                self.state = "WIN"
                self.state_timer = 0.0
                sounds.append("win")
            else:
                self._spawn_food()
                sounds.append("eat")

    def _trigger_crash(self, sounds: list[str]) -> None:
        self.state = "DYING"
        self.state_timer = 0.0
        self._turn_queue.clear()
        self._gulp_positions.clear()
        sounds.append("crash")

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

    def _render_food(self, uhm: UnicornHATMini) -> None:
        if self.food is None:
            return
        fx, fy = self.food
        # Pure ruby-red pulse (G=0 so food never flips green on softer Red dies)
        pulse = 0.55 + 0.45 * math.sin(self.anim_clock * 7.5)
        uhm.set_pixel(fx, fy, int(round(255 * pulse)), 0, 0)

    def _render_snake(self, uhm: UnicornHATMini) -> None:
        length = len(self.body)
        # Draw tail-to-head so head always takes visual priority
        for idx in range(length - 1, -1, -1):
            x, y = self.body[idx]
            gulp_boost = 0.0
            for pos in self._gulp_positions:
                dist = abs(idx - pos)
                if dist < 1.5:
                    gulp_boost = max(gulp_boost, 1.0 - dist / 1.5)

            r, g, b = segment_gradient_rgb(idx, length, gulp_boost=gulp_boost)
            if self.state == "READY" and idx == 0:
                # Subtle breathing beacon while waiting to launch
                breath = 0.72 + 0.28 * math.sin(self.anim_clock * 6.0)
                r = int(round(r * breath))
                g = int(round(g * breath))
                b = int(round(b * breath))
            uhm.set_pixel(x, y, r, g, b)

    def _render_dying(self, uhm: UnicornHATMini) -> None:
        length = len(self.body)
        progress = min(1.0, self.state_timer / DEATH_ANIM_DURATION)
        shock_idx = progress * max(1, length)

        for idx in range(length - 1, -1, -1):
            x, y = self.body[idx]
            if idx == 0 and self.state_timer < 0.14:
                uhm.set_pixel(x, y, 255, 255, 255)
            elif idx <= shock_idx:
                fade = max(0.22, 1.0 - 0.65 * progress)
                uhm.set_pixel(x, y, int(round(255 * fade)), 0, 0)
            else:
                r, g, b = segment_gradient_rgb(idx, length)
                uhm.set_pixel(x, y, r // 2, g // 2, b // 2)

    def _render_win(self, uhm: UnicornHATMini) -> None:
        length = len(self.body)
        for idx, (x, y) in enumerate(self.body):
            hue = (idx / max(1, length) - self.state_timer * 1.2) % 1.0
            r, g, b = [int(round(c * 255)) for c in colorsys.hsv_to_rgb(hue, 0.9, 0.95)]
            uhm.set_pixel(x, y, r, g, b)

    def _render_game_over(self, uhm: UnicornHATMini) -> None:
        # Decorative coiled-snake gradient side columns on x=1 and x=15 for 2-digit scores
        if self.score < 100:
            for y in range(HEIGHT):
                if self.is_new_best and self.score > 0:
                    hue = (y / HEIGHT + self.state_timer * 0.65) % 1.0
                    r, g, b = [int(round(c * 255)) for c in colorsys.hsv_to_rgb(hue, 0.88, 0.9)]
                else:
                    r, g, b = segment_gradient_rgb(y + 1, HEIGHT + 1)
                    pulse = 0.55 + 0.30 * math.sin(self.state_timer * 3.2 + y * 0.5)
                    r = int(round(r * pulse))
                    g = int(round(g * pulse))
                    b = int(round(b * pulse))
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
            elif self.state == "WIN":
                self._render_win(uhm)
            elif self.state == "DYING":
                self._render_dying(uhm)
            else:
                self._render_food(uhm)
                self._render_snake(uhm)


def build_sound_bank() -> SoundBank:
    """Create the retro arcade SoundBank for Gradient Snake."""
    return SoundBank(
        {
            "start": make_wav(440.0, 660.0, duration=0.06, volume=0.25, waveform="synth"),
            "turn": make_wav(330.0, 420.0, duration=0.026, volume=0.16, waveform="triangle"),
            "eat": make_sequence(
                [(587.33, 0.045), (880.00, 0.085)],
                gap=0.005,
                volume=0.30,
                waveform="synth",
            ),
            "crash": make_sequence(
                [(196.0, 110.0, 0.09), (130.81, 65.41, 0.18)],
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
            "win": make_sequence(
                [
                    (523.25, 0.06),
                    (659.25, 0.06),
                    (783.99, 0.06),
                    (1046.50, 0.07),
                    (1318.51, 0.18),
                ],
                gap=0.008,
                volume=0.32,
                waveform="synth",
            ),
            "ready": make_wav(523.25, 783.99, duration=0.06, volume=0.24, waveform="synth"),
        }
    )


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Gradient Snake for Unicorn HAT Mini (17x7).")
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--relative",
        action="store_true",
        help="Use 2-button relative steering (A = Turn Left CCW, X = Turn Right CW).",
    )
    group.add_argument(
        "--cardinal",
        action="store_true",
        help="Use 4-button cardinal steering (A/Left, B/Right, X/Up, Y/Down) [default].",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = _parse_args(argv)
    mode: ControlMode = "relative" if args.relative else "cardinal"

    uhm = create_display(rotation=0)  # Full 17x7 landscape arena (119 cells)
    pacer = DisplayPacer(uhm)

    sfx = build_sound_bank()
    game = SnakeGame(on_sound=sfx.play, control_mode=mode)

    button_a = Button(PIN_A)
    button_b = Button(PIN_B)
    button_x = Button(PIN_X)
    button_y = Button(PIN_Y)

    button_a.when_pressed = game.press_a
    button_b.when_pressed = game.press_b
    button_x.when_pressed = game.press_x
    button_y.when_pressed = game.press_y

    if mode == "relative":
        controls_banner = (
            "  Mode: 2-Button Relative Steering\n"
            "  [A] Turn Left (CCW)  |  [X] Turn Right (CW)"
        )
    else:
        controls_banner = (
            "  Mode: 4-Button Cardinal Steering (pass --relative for 2-button turn mode)\n"
            "  [A / Left] Left  |  [B / Right] Right  |  [X / Up] Up  |  [Y / Down] Down"
        )

    print(
        f"Gradient Snake (17x7) running! [audio: {sfx.backend}]\n"
        f"{controls_banner}\n"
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
