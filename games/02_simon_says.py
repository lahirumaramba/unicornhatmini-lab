#!/usr/bin/env python3
"""Game 02: Simon Says (4-Corner Memory) — Unicorn HAT Mini Edition.

The four corners of the 17x7 RGB matrix pulse an expanding color & musical
pattern that maps 1:1 to the four physical corner buttons:

  Button A (Top-Left)     : Red   (A4  — 440.00 Hz)
  Button B (Bottom-Left)  : Blue  (E4  — 329.63 Hz)
  Button X (Top-Right)    : Cyan  (C#5 — 554.37 Hz)
  Button Y (Bottom-Right) : Green (E5  — 659.25 Hz)

Watch the sequence from the center beacon, then repeat it back using the
matching corner buttons! Each completed round appends a new step and gently
quickens playback speed.

Controls:
  Button A (Pin 5  / A, W, Left)  : Top-Left Red corner
  Button B (Pin 6  / B, S, Right) : Bottom-Left Blue corner
  Button X (Pin 16 / X, Up)       : Top-Right Cyan corner
  Button Y (Pin 24 / Y, Down)     : Bottom-Right Green corner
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
CENTER_X = WIDTH // 2   # 8
CENTER_Y = HEIGHT // 2  # 3

RGB = tuple[int, int, int]

# Timing constants (seconds)
INITIAL_LEAD_IN = 0.65
ROUND_CLEAR_PAUSE = 0.55
INPUT_TIMEOUT = 6.0
PULSE_EXPAND_TIME = 0.15
PULSE_FADE_DURATION = 0.26
INPUT_HOLD_DURATION = 0.24
DEATH_ANIM_DURATION = 0.72
RESTART_COOLDOWN = 0.30


@dataclass(frozen=True)
class CornerSpec:
    key: str
    anchor_x: int
    anchor_y: int
    x_range: tuple[int, int]  # inclusive (x_min, x_max)
    y_range: tuple[int, int]  # inclusive (y_min, y_max)
    active_rgb: RGB           # Pure 1- or 2-channel RGB for clean HT16D35A PWM
    idle_rgb: RGB
    freq_hz: float


# Direct 1:1 physical corner mapping on 17x7 landscape Unicorn HAT Mini.
# Avoids R+G (Yellow) mixes because unbinned SMD Red dies drop out on ~25% of
# pixels when co-driven with Green; Red, Royal Blue, Cyan (G+B), and Green are
# 100% uniform across the entire matrix.
CORNER_SPECS: dict[str, CornerSpec] = {
    "A": CornerSpec(
        key="A",
        anchor_x=0,
        anchor_y=0,
        x_range=(0, 6),
        y_range=(0, 2),
        active_rgb=(255, 0, 0),    # Pure Red
        idle_rgb=(72, 0, 0),
        freq_hz=440.00,            # A4
    ),
    "B": CornerSpec(
        key="B",
        anchor_x=0,
        anchor_y=HEIGHT - 1,
        x_range=(0, 6),
        y_range=(4, 6),
        active_rgb=(0, 0, 255),    # Deep Royal Blue
        idle_rgb=(0, 0, 84),
        freq_hz=329.63,            # E4
    ),
    "X": CornerSpec(
        key="X",
        anchor_x=WIDTH - 1,
        anchor_y=0,
        x_range=(10, 16),
        y_range=(0, 2),
        active_rgb=(0, 255, 220),  # Bright Ice Cyan (G+B only -> 100% uniform)
        idle_rgb=(0, 68, 60),
        freq_hz=554.37,            # C#5
    ),
    "Y": CornerSpec(
        key="Y",
        anchor_x=WIDTH - 1,
        anchor_y=HEIGHT - 1,
        x_range=(10, 16),
        y_range=(4, 6),
        active_rgb=(0, 240, 0),    # Pure Emerald Green
        idle_rgb=(0, 68, 0),
        freq_hz=659.25,            # E5
    ),
}

CORNER_ORDER: tuple[str, ...] = ("A", "B", "X", "Y")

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
    clamped = max(0.0, min(1.0, factor))
    return (
        min(255, int(round(rgb[0] * clamped))),
        min(255, int(round(rgb[1] * clamped))),
        min(255, int(round(rgb[2] * clamped))),
    )


def _lerp_rgb(a: RGB, b: RGB, t: float) -> RGB:
    clamped = max(0.0, min(1.0, t))
    return (
        min(255, int(round(a[0] + (b[0] - a[0]) * clamped))),
        min(255, int(round(a[1] + (b[1] - a[1]) * clamped))),
        min(255, int(round(a[2] + (b[2] - a[2]) * clamped))),
    )


class SimonSaysGame:
    """Pure state machine & renderer for 17x7 4-Corner Simon Says."""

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

    def _random_corner(self) -> str:
        return self._rng.choice(CORNER_ORDER)

    def reset(self) -> None:
        with self._lock:
            # States: "WATCH" | "INPUT" | "DYING" | "GAME_OVER"
            self.state = "WATCH"
            self.score = 0
            self.is_new_best = False
            self.sequence: list[str] = [self._random_corner()]
            self.watch_index = 0
            self.input_index = 0
            self._watch_subphase = "LEAD_IN"  # "LEAD_IN" | "CELEBRATE" | "ON" | "GAP"
            self._phase_timer = INITIAL_LEAD_IN
            self.input_timer = INPUT_TIMEOUT
            self.state_timer = 0.0
            self.anim_clock = 0.0

            self.expected_corner: str | None = None
            self.wrong_corner: str | None = None

            # Per-corner expanding pulse state: (elapsed_age, hold_duration)
            self._pulses: dict[str, tuple[float, float] | None] = {
                k: None for k in CORNER_ORDER
            }

    @property
    def round_number(self) -> int:
        return len(self.sequence)

    def playback_timings(self) -> tuple[float, float]:
        """Return `(flash_duration, gap_duration)` scaled by current sequence length."""
        n = len(self.sequence)
        if n <= 4:
            return (0.40, 0.15)
        if n <= 8:
            return (0.33, 0.12)
        if n <= 12:
            return (0.27, 0.10)
        return (0.22, 0.085)

    def _trigger_pulse(self, corner: str, hold: float) -> None:
        self._pulses[corner] = (0.0, hold)

    def _advance_pulses(self, dt: float) -> None:
        for key, pulse in list(self._pulses.items()):
            if pulse is None:
                continue
            age, hold = pulse
            next_age = age + dt
            if next_age >= hold + PULSE_FADE_DURATION:
                self._pulses[key] = None
            else:
                self._pulses[key] = (next_age, hold)

    # --- Player Input ---

    def press(self, corner: str) -> bool:
        """Handle a corner button press (`'A'`, `'B'`, `'X'`, or `'Y'`).

        Returns True if the press was accepted as a valid action (correct note
        or game-over restart), or False if ignored/wrong.
        """
        if corner not in CORNER_SPECS:
            raise ValueError(f"Unknown corner key: {corner!r}")

        sounds: list[str] = []
        accepted = False

        with self._lock:
            if self.state == "GAME_OVER":
                if self.state_timer >= RESTART_COOLDOWN:
                    self.reset()
                    sounds.append("ready")
                    accepted = True
            elif self.state == "INPUT":
                expected = self.sequence[self.input_index]
                if corner == expected:
                    accepted = True
                    self._trigger_pulse(corner, INPUT_HOLD_DURATION)
                    sounds.append(f"note_{corner}")
                    self.input_index += 1
                    self.input_timer = INPUT_TIMEOUT

                    if self.input_index >= len(self.sequence):
                        self.score = len(self.sequence)
                        if self.score > self.best_score:
                            self.best_score = self.score
                            self.is_new_best = True
                        self.sequence.append(self._random_corner())
                        self.state = "WATCH"
                        self.watch_index = 0
                        self.input_index = 0
                        self._watch_subphase = "CELEBRATE"
                        self._phase_timer = ROUND_CLEAR_PAUSE
                        sounds.append("round_ok")
                else:
                    self.expected_corner = expected
                    self.wrong_corner = corner
                    self._trigger_pulse(corner, 0.18)
                    self.state = "DYING"
                    self.state_timer = 0.0
                    sounds.append("wrong")

        for name in sounds:
            self._emit_sound(name)
        return accepted

    def press_a(self) -> None:
        self.press("A")

    def press_b(self) -> None:
        self.press("B")

    def press_x(self) -> None:
        self.press("X")

    def press_y(self) -> None:
        self.press("Y")

    # --- Simulation Step ---

    def update(self, dt: float) -> None:
        if dt <= 0.0:
            return

        sounds: list[str] = []
        with self._lock:
            self.anim_clock += dt
            remaining = dt

            while remaining > 1e-9:
                if self.state == "WATCH":
                    step = min(remaining, max(1e-6, self._phase_timer))
                    self._advance_pulses(step)
                    self._phase_timer -= step
                    remaining -= step

                    if self._phase_timer <= 1e-9:
                        flash_dur, gap_dur = self.playback_timings()
                        if self._watch_subphase in ("LEAD_IN", "CELEBRATE"):
                            corner = self.sequence[0]
                            self.watch_index = 0
                            self._watch_subphase = "ON"
                            self._phase_timer = flash_dur
                            self._trigger_pulse(corner, flash_dur)
                            sounds.append(f"note_{corner}")
                        elif self._watch_subphase == "ON":
                            self._watch_subphase = "GAP"
                            self._phase_timer = gap_dur
                        elif self._watch_subphase == "GAP":
                            self.watch_index += 1
                            if self.watch_index < len(self.sequence):
                                corner = self.sequence[self.watch_index]
                                self._watch_subphase = "ON"
                                self._phase_timer = flash_dur
                                self._trigger_pulse(corner, flash_dur)
                                sounds.append(f"note_{corner}")
                            else:
                                self.state = "INPUT"
                                self.input_index = 0
                                self.input_timer = INPUT_TIMEOUT

                elif self.state == "INPUT":
                    step = min(remaining, max(1e-6, self.input_timer))
                    self._advance_pulses(step)
                    self.input_timer -= step
                    remaining -= step

                    if self.input_timer <= 1e-9:
                        self.expected_corner = self.sequence[self.input_index]
                        self.wrong_corner = None
                        self.state = "DYING"
                        self.state_timer = 0.0
                        sounds.append("wrong")

                elif self.state == "DYING":
                    needed = max(1e-6, DEATH_ANIM_DURATION - self.state_timer)
                    step = min(remaining, needed)
                    self._advance_pulses(step)
                    self.state_timer += step
                    remaining -= step

                    if self.state_timer >= DEATH_ANIM_DURATION - 1e-9:
                        self.state = "GAME_OVER"
                        self.state_timer = 0.0
                        if self.is_new_best and self.score > 0:
                            sounds.append("new_best")

                elif self.state == "GAME_OVER":
                    self._advance_pulses(remaining)
                    self.state_timer += remaining
                    remaining = 0.0

        for name in sounds:
            self._emit_sound(name)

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

    def _corner_pixel_rgb(self, spec: CornerSpec, x: int, y: int) -> RGB:
        dx = abs(x - spec.anchor_x)
        dy = abs(y - spec.anchor_y)
        is_inner_pad = dx < 3 and dy < 2
        base_rgb: RGB = spec.idle_rgb if is_inner_pad else (0, 0, 0)

        pulse = self._pulses[spec.key]
        if pulse is None:
            return base_rgb

        age, hold = pulse
        # Normalized radial distance from physical button corner (0.0 -> ~1.15)
        dist = math.hypot(dx / 6.0, dy / 2.2)

        # Outward-expanding wave front across the 7x3 corner quadrant
        expand_t = min(1.0, age / PULSE_EXPAND_TIME)
        wave_radius = 0.22 + 1.15 * expand_t
        if dist > wave_radius:
            return base_rgb

        if age <= hold:
            fade = 1.0
        else:
            fade = max(0.0, 1.0 - (age - hold) / PULSE_FADE_DURATION) ** 1.6

        # Spatial falloff keeps the physical corner hottest while blooming outward
        spatial = max(0.32, 1.0 - 0.48 * dist)
        # Subtle bright crest along the expanding wavefront
        crest = max(0.0, 1.0 - abs(wave_radius - dist) * 3.5) * (1.0 - expand_t * 0.5)
        intensity = min(1.0, (spatial + 0.30 * crest) * fade)
        return _lerp_rgb(base_rgb, spec.active_rgb, intensity)

    def _render_corners(self, uhm: UnicornHATMini) -> None:
        for spec in CORNER_SPECS.values():
            x0, x1 = spec.x_range
            y0, y1 = spec.y_range
            for y in range(y0, y1 + 1):
                for x in range(x0, x1 + 1):
                    r, g, b = self._corner_pixel_rgb(spec, x, y)
                    if r or g or b:
                        uhm.set_pixel(x, y, r, g, b)

    def _render_center_hub(self, uhm: UnicornHATMini) -> None:
        if self.state == "WATCH":
            if self._watch_subphase == "CELEBRATE":
                # Celebratory emerald burst across the center diamond
                t = 1.0 - max(0.0, self._phase_timer / ROUND_CLEAR_PAUSE)
                ring = _scale_rgb((0, 240, 110), 1.0 - 0.5 * t)
                uhm.set_pixel(CENTER_X, CENTER_Y, 180, 255, 180)
                for ox, oy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                    uhm.set_pixel(CENTER_X + ox, CENTER_Y + oy, *ring)
            else:
                # Violet "listen / watch" eye in the center
                pulse = 0.55 + 0.45 * math.sin(self.anim_clock * 7.5)
                core = _scale_rgb((195, 0, 255), pulse)
                halo = _scale_rgb((90, 0, 140), pulse * 0.6)
                uhm.set_pixel(CENTER_X, CENTER_Y, *core)
                uhm.set_pixel(CENTER_X, CENTER_Y - 1, *halo)
                uhm.set_pixel(CENTER_X, CENTER_Y + 1, *halo)
            return

        if self.state == "INPUT":
            # Progress pips along center row y=3 (columns 5..11 around center)
            total = len(self.sequence)
            done = self.input_index
            pip_cols = (5, 6, 7, 9, 10, 11)
            lit_pips = round((done / max(1, total)) * len(pip_cols))
            for idx, col in enumerate(pip_cols):
                if idx < lit_pips:
                    uhm.set_pixel(col, CENTER_Y, 0, 150, 95)

            # Center prompt dot: crisp emerald-aqua, switching to red warning blink near timeout
            if self.input_timer < 1.5:
                blink = 0.35 + 0.65 * abs(math.sin(self.anim_clock * 14.0))
                uhm.set_pixel(CENTER_X, CENTER_Y, *_scale_rgb((255, 0, 0), blink))
            else:
                pulse = 0.70 + 0.30 * math.sin(self.anim_clock * 5.0)
                uhm.set_pixel(CENTER_X, CENTER_Y, *_scale_rgb((0, 240, 180), pulse))

    def _render_dying(self, uhm: UnicornHATMini) -> None:
        # Blink the expected corner pad so the player sees what the right answer was
        blink_on = int(self.state_timer * 10.0) % 2 == 0
        for spec in CORNER_SPECS.values():
            is_expected = spec.key == self.expected_corner
            x0, x1 = spec.x_range
            y0, y1 = spec.y_range
            for y in range(y0, y1 + 1):
                for x in range(x0, x1 + 1):
                    dx = abs(x - spec.anchor_x)
                    dy = abs(y - spec.anchor_y)
                    if is_expected and blink_on and dx < 4 and dy < 2:
                        uhm.set_pixel(x, y, *spec.active_rgb)
                    elif dx < 3 and dy < 2:
                        uhm.set_pixel(x, y, *_scale_rgb(spec.idle_rgb, 0.5))

        # Crimson error X at center (cols 7..9, rows 2..4)
        fade = max(0.25, 1.0 - 0.5 * (self.state_timer / DEATH_ANIM_DURATION))
        err = _scale_rgb((255, 0, 0), fade)
        for d in (-1, 0, 1):
            uhm.set_pixel(CENTER_X + d, CENTER_Y + d, *err)
            uhm.set_pixel(CENTER_X + d, CENTER_Y - d, *err)

    def _render_game_over(self, uhm: UnicornHATMini) -> None:
        # Frame the score with the 4 iconic Simon corner gems (or rainbow on new best)
        for idx, key in enumerate(CORNER_ORDER):
            spec = CORNER_SPECS[key]
            for dy in range(2):
                for dx in range(2):
                    px = spec.anchor_x + (dx if spec.anchor_x == 0 else -dx)
                    py = spec.anchor_y + (dy if spec.anchor_y == 0 else -dy)
                    if self.is_new_best and self.score > 0:
                        hue = (idx * 0.25 + self.state_timer * 0.65) % 1.0
                        r, g, b = [int(c * 255) for c in colorsys.hsv_to_rgb(hue, 0.9, 0.92)]
                        uhm.set_pixel(px, py, r, g, b)
                    else:
                        pulse = 0.55 + 0.35 * math.sin(self.state_timer * 3.2 + idx * 1.1)
                        uhm.set_pixel(px, py, *_scale_rgb(spec.active_rgb, pulse * 0.65))

        if self.score < 100:
            digits = f"{self.score:02d}"
            if self.is_new_best and self.score > 0:
                lead_rgb = (0, 95, 85) if self.score < 10 else (0, 255, 220)
                ones_rgb = (0, 255, 220)
            else:
                lead_rgb = (0, 42, 95) if self.score < 10 else (0, 165, 255)
                ones_rgb = (0, 210, 255)
            self._draw_glyph(uhm, digits[0], 5, 1, lead_rgb)
            self._draw_glyph(uhm, digits[1], 9, 1, ones_rgb)
        else:
            capped = min(999, self.score)
            digits = f"{capped:03d}"
            main_rgb = (0, 255, 220) if self.is_new_best else (0, 195, 255)
            self._draw_glyph(uhm, digits[0], 3, 1, main_rgb)
            self._draw_glyph(uhm, digits[1], 7, 1, main_rgb)
            self._draw_glyph(uhm, digits[2], 11, 1, main_rgb)

    def render(self, uhm: UnicornHATMini) -> None:
        with self._lock:
            uhm.clear()
            if self.state == "GAME_OVER":
                self._render_game_over(uhm)
            elif self.state == "DYING":
                self._render_dying(uhm)
            else:
                self._render_corners(uhm)
                self._render_center_hub(uhm)


def build_sound_bank() -> SoundBank:
    """Create the classic 4-note triad SoundBank for Simon Says."""
    return SoundBank(
        {
            "note_A": make_wav(440.00, 440.00, duration=0.22, volume=0.30, waveform="synth"),
            "note_B": make_wav(329.63, 329.63, duration=0.22, volume=0.32, waveform="synth"),
            "note_X": make_wav(554.37, 554.37, duration=0.22, volume=0.29, waveform="synth"),
            "note_Y": make_wav(659.25, 659.25, duration=0.22, volume=0.28, waveform="synth"),
            "round_ok": make_sequence(
                [(554.37, 0.045), (659.25, 0.045), (880.00, 0.095)],
                gap=0.006,
                volume=0.26,
                waveform="synth",
            ),
            "wrong": make_sequence(
                [(138.59, 110.0, 0.14), (110.0, 82.41, 0.24)],
                gap=0.008,
                volume=0.34,
                waveform="square",
            ),
            "new_best": make_sequence(
                [(440.00, 0.055), (554.37, 0.055), (659.25, 0.055), (880.00, 0.14)],
                gap=0.008,
                volume=0.30,
                waveform="synth",
            ),
            "ready": make_wav(440.00, 659.25, duration=0.065, volume=0.24, waveform="synth"),
        }
    )


def main() -> None:
    uhm = create_display(rotation=0)  # 17x7 landscape, 0.45 diffuser brightness, 500 kHz SPI
    pacer = DisplayPacer(uhm)

    sfx = build_sound_bank()
    game = SimonSaysGame(on_sound=sfx.play)

    button_a = Button(PIN_A)
    button_b = Button(PIN_B)
    button_x = Button(PIN_X)
    button_y = Button(PIN_Y)

    button_a.when_pressed = game.press_a
    button_b.when_pressed = game.press_b
    button_x.when_pressed = game.press_x
    button_y.when_pressed = game.press_y

    print(
        f"Simon Says (17x7 4-Corner Memory) running! [audio: {sfx.backend}]\n"
        "  [A] Top-Left Red     |  [X] Top-Right Cyan\n"
        "  [B] Bottom-Left Blue |  [Y] Bottom-Right Green\n"
        "  Watch the pattern, then repeat it! Press Esc or Ctrl+C to quit."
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
