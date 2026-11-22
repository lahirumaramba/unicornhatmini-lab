#!/usr/bin/env python3
"""Game 01: Mattel Auto Race (1976) — Unicorn HAT Mini Edition.

Vertical handheld 4-lap time-trial racer inspired by the 1976 Mattel
Electronics Auto Race, built for 7x17 portrait orientation (`set_rotation(90)`)
with gear-pitched piezo engine pulses and retro arcade SFX.

Hold your Raspberry Pi vertically (90 deg counter-clockwise) or run directly
in the desktop simulator (which automatically rotates to portrait handheld mode):

Controls:
  Button A (Pin 5  / Left Arrow)  : Steer Left
  Button B (Pin 6  / Right Arrow) : Steer Right
  Button X (Pin 16 / Up Arrow)    : Shift Gear Up (1 -> 4)
  Button Y (Pin 24 / Down Arrow)  : Shift Gear Down (4 -> 1)
  (On Win / Time Up screen, press any button to race again!)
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

WIDTH = 7
HEIGHT = 17
LANE_COLS = (1, 3, 5)
TOTAL_LAPS = 4
RACE_TIME_LIMIT = 50.0

# Gear 1..4 tuning:
#   (traffic_rows_per_sec, climb_rows_per_sec, road_scroll_speed, engine_tick_interval, tail_rgb)
# Palette avoids R+G yellow mixes so every LED on hardware stays uniform.
GEAR_SPECS: dict[int, tuple[float, float, float, float, tuple[int, int, int]]] = {
    1: (4.4, 1.0, 5.5, 0.25, (0, 240, 0)),      # Gear 1: Emerald Green
    2: (7.0, 2.2, 9.5, 0.17, (0, 225, 255)),    # Gear 2: Ice Cyan
    3: (10.0, 3.6, 14.5, 0.12, (0, 70, 255)),   # Gear 3: Royal Blue
    4: (13.4, 5.2, 20.0, 0.085, (220, 0, 255)), # Gear 4: Overdrive Magenta
}

# Tiny 3x5 pixel glyphs (each row is a 3-bit int, MSB = left pixel) for Win/Time-Up readout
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
    "L": (0b100, 0b100, 0b100, 0b100, 0b111),
}


@dataclass
class TrafficCar:
    lane: int  # 0, 1, or 2
    y: float   # Front bumper row (0.0 = top -> 17.0 = bottom)


class AutoRaceGame:
    """Pure game-state machine for 7x17 Mattel Auto Race."""

    def __init__(
        self,
        rng: random.Random | None = None,
        on_sound: Callable[[str], None] | None = None,
    ) -> None:
        self._rng = rng or random.Random()
        self._on_sound = on_sound
        self._lock = threading.RLock()
        self.reset()

    def _emit_sound(self, name: str) -> None:
        if self._on_sound is not None:
            self._on_sound(name)

    def reset(self) -> None:
        with self._lock:
            self.state = "RACING"  # "RACING" | "WIN" | "TIME_UP"
            self.lane = 1
            self.gear = 1
            self.lap = 0  # Completed laps: 0..4
            self.player_y = 15.0
            self.time_left = RACE_TIME_LIMIT
            self.elapsed = 0.0
            self.road_phase = 0.0
            self.bump_timer = 0.0
            self.lap_flash_timer = 0.0
            self.end_anim_timer = 0.0
            self._engine_timer = 0.0
            self._last_warn_sec: int | None = None
            self.traffic: list[TrafficCar] = []
            self._spawn_dist_accum = 3.2  # Spawn first car shortly after start

    # --- Player Input Actions ---

    def steer_left(self) -> None:
        sound: str | None = None
        with self._lock:
            if self.state != "RACING":
                if self._try_restart():
                    sound = "ready"
            elif self.lane > 0:
                self.lane -= 1
                sound = "steer"
        if sound is not None:
            self._emit_sound(sound)

    def steer_right(self) -> None:
        sound: str | None = None
        with self._lock:
            if self.state != "RACING":
                if self._try_restart():
                    sound = "ready"
            elif self.lane < 2:
                self.lane += 1
                sound = "steer"
        if sound is not None:
            self._emit_sound(sound)

    def gear_up(self) -> None:
        sound: str | None = None
        with self._lock:
            if self.state != "RACING":
                if self._try_restart():
                    sound = "ready"
            elif self.gear < 4:
                self.gear += 1
                self._engine_timer = 0.0
                sound = f"shift_up_{self.gear}"
        if sound is not None:
            self._emit_sound(sound)

    def gear_down(self) -> None:
        sound: str | None = None
        with self._lock:
            if self.state != "RACING":
                if self._try_restart():
                    sound = "ready"
            elif self.gear > 1:
                self.gear -= 1
                self._engine_timer = 0.0
                sound = "shift_down"
        if sound is not None:
            self._emit_sound(sound)

    def _try_restart(self) -> bool:
        # Ignore accidental button mashing during the first 0.6s of Win/Loss screen
        if self.end_anim_timer >= 0.6:
            self.reset()
            return True
        return False

    # --- Simulation Step ---

    def _spawn_traffic_row(self) -> None:
        """Spawn 1 (or occasionally 2 on higher laps) cars while guaranteeing a clear lane."""
        busy_top = {car.lane for car in self.traffic if car.y < 5.0}
        available = [ln for ln in (0, 1, 2) if ln not in busy_top]
        if not available:
            return

        # Never block all 3 lanes near the top at once!
        max_can_add = max(0, 2 - len(busy_top))
        if max_can_add == 0:
            return

        double_chance = 0.15 + 0.12 * self.lap  # 15% on Lap 1 -> 51% on Lap 4
        count = 2 if (max_can_add >= 2 and self._rng.random() < double_chance) else 1
        chosen = self._rng.sample(available, k=min(count, len(available)))
        for ln in chosen:
            # Slight vertical stagger when spawning 2 cars so lanes feel organic
            stagger = -1.2 if (len(chosen) == 2 and ln == chosen[1]) else 0.0
            self.traffic.append(TrafficCar(lane=ln, y=stagger))

    def update(self, dt: float) -> None:
        if dt <= 0.0:
            return

        sounds: list[str] = []
        with self._lock:
            if self.state != "RACING":
                self.end_anim_timer += dt
                return

            self.elapsed += dt
            self.time_left = max(0.0, self.time_left - dt)
            if self.time_left <= 0.0:
                self.state = "TIME_UP"
                self.end_anim_timer = 0.0
                sounds.append("time_up")
            else:
                # Final 5-second low-time warning pip once per whole second
                if 0.0 < self.time_left <= 5.0:
                    warn_sec = math.ceil(self.time_left)
                    if warn_sec != self._last_warn_sec:
                        self._last_warn_sec = warn_sec
                        sounds.append("low_time")

                if self.lap_flash_timer > 0.0:
                    self.lap_flash_timer = max(0.0, self.lap_flash_timer - dt)

                traffic_speed, climb_speed, scroll_speed, engine_period, _ = GEAR_SPECS[self.gear]

                # During post-collision bump stun, car stalls briefly before climbing again
                if self.bump_timer > 0.0:
                    self.bump_timer = max(0.0, self.bump_timer - dt)
                    effective_climb = 0.0
                    effective_traffic = traffic_speed * 0.65
                else:
                    effective_climb = climb_speed
                    effective_traffic = traffic_speed
                    self._engine_timer += dt
                    if self._engine_timer >= engine_period:
                        self._engine_timer %= engine_period
                        sounds.append(f"engine_{self.gear}")

                self.road_phase = (self.road_phase + scroll_speed * dt) % 3.0
                self.player_y = max(0.0, self.player_y - effective_climb * dt)

                # Advance oncoming traffic downward
                next_traffic: list[TrafficCar] = []
                for car in self.traffic:
                    car.y += effective_traffic * dt
                    if car.y - 1.0 < HEIGHT:
                        next_traffic.append(car)
                self.traffic = next_traffic

                # Distance-based traffic spawning (tighter spacing on later laps)
                self._spawn_dist_accum += effective_traffic * dt
                target_gap = max(4.4, 6.2 - 0.45 * self.lap)
                if self._spawn_dist_accum >= target_gap:
                    self._spawn_dist_accum -= target_gap
                    self._spawn_traffic_row()

                # Check collision against player car (occupies nose `py` and tail `py + 1`)
                if self.bump_timer <= 0.0:
                    p_nose = int(round(self.player_y))
                    p_tail = min(HEIGHT - 1, p_nose + 1)
                    for car in list(self.traffic):
                        if car.lane != self.lane:
                            continue
                        c_front = int(round(car.y))
                        c_back = c_front - 1
                        if max(p_nose, c_back) <= min(p_tail, c_front):
                            # Classic Mattel collision: push back + downshift to Gear 1!
                            self.traffic.remove(car)
                            self.player_y = min(15.0, self.player_y + 4.0)
                            self.gear = 1
                            self.bump_timer = 0.45
                            self._engine_timer = 0.0
                            sounds.append("crash")
                            break

                # Check Lap Completion (reaching top edge `y <= 0.4`)
                if self.player_y <= 0.4:
                    self.lap += 1
                    if self.lap >= TOTAL_LAPS:
                        self.state = "WIN"
                        self.end_anim_timer = 0.0
                        sounds.append("win")
                    else:
                        self.lap_flash_timer = 0.35
                        self.player_y = 15.0
                        # Clear bottom-area cars so new lap start is always clean
                        self.traffic = [c for c in self.traffic if c.y < 10.5]
                        sounds.append("lap")

        for name in sounds:
            self._emit_sound(name)

    # --- Rendering onto UnicornHATMini (7x17 logical grid) ---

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

    def _draw_lap_pips(self, uhm: UnicornHATMini, pulse_t: float) -> None:
        pip_cols = (0, 2, 4, 6)
        for idx, px in enumerate(pip_cols):
            if idx < self.lap:
                uhm.set_pixel(px, 0, 0, 255, 220)  # Solid Ice Cyan = completed lap
            elif idx == self.lap and self.state == "RACING":
                v = int(120 + 110 * (0.5 + 0.5 * (1.0 if int(pulse_t * 6) % 2 == 0 else -0.3)))
                uhm.set_pixel(px, 0, 0, v, min(255, v + 35))
            else:
                uhm.set_pixel(px, 0, 0, 20, 48)

    def render(self, uhm: UnicornHATMini) -> None:
        with self._lock:
            uhm.clear()

            if self.state == "WIN":
                self._render_win(uhm)
                return
            if self.state == "TIME_UP":
                self._render_time_up(uhm)
                return

            # 1. Animated road shoulders on x=0 and x=6 + integrated countdown timer bar
            time_ratio = self.time_left / RACE_TIME_LIMIT
            timer_cutoff = 1 + int(round((1.0 - time_ratio) * (HEIGHT - 1)))
            if time_ratio > 0.45:
                curb_lit = (0, 210, 110)
            elif time_ratio > 0.20:
                curb_lit = (170, 0, 255)
            else:
                curb_lit = (255, 0, 0)

            phase_step = int(self.road_phase)
            for y in range(1, HEIGHT):
                is_dash = ((y - phase_step) % 3) == 0
                if not is_dash:
                    continue
                c = curb_lit if y >= timer_cutoff else (0, 18, 44)
                uhm.set_pixel(0, y, *c)
                uhm.set_pixel(WIDTH - 1, y, *c)

            # 2. Oncoming Crimson traffic cars (2-pixel vertical blips, pure R)
            for car in self.traffic:
                cx = LANE_COLS[car.lane]
                front_y = int(round(car.y))
                back_y = front_y - 1
                if 1 <= front_y < HEIGHT:
                    uhm.set_pixel(cx, front_y, 255, 0, 0)
                if 1 <= back_y < HEIGHT:
                    uhm.set_pixel(cx, back_y, 135, 0, 0)

            # 3. Player race car (bright cyan-mint nose + gear-colored engine exhaust tail)
            px = LANE_COLS[self.lane]
            py = max(0, min(HEIGHT - 1, int(round(self.player_y))))
            _, _, _, _, tail_rgb = GEAR_SPECS[self.gear]

            blink_hide = self.bump_timer > 0.0 and (int(self.bump_timer * 24) % 2 == 1)
            if not blink_hide:
                nose_rgb = (255, 0, 110) if self.bump_timer > 0.0 else (190, 255, 255)
                uhm.set_pixel(px, py, *nose_rgb)
                if py + 1 < HEIGHT:
                    uhm.set_pixel(px, py + 1, *tail_rgb)

            # 4. Lap-completion finish flash & top-row Lap pips
            if self.lap_flash_timer > 0.0:
                for x in range(WIDTH):
                    uhm.set_pixel(x, 0, 0, 255, 160)
            else:
                self._draw_lap_pips(uhm, self.elapsed)

    def _render_win(self, uhm: UnicornHATMini) -> None:
        # Animated rainbow checkered shoulders + elapsed race seconds ("00".."50")
        for y in range(1, HEIGHT):
            if (y + int(self.end_anim_timer * 10)) % 2 == 0:
                hue = (y / HEIGHT + self.end_anim_timer * 0.5) % 1.0
                r, g, b = [int(c * 255) for c in colorsys.hsv_to_rgb(hue, 0.85, 0.9)]
                uhm.set_pixel(0, y, r, g, b)
                uhm.set_pixel(WIDTH - 1, y, r, g, b)

        self._draw_lap_pips(uhm, self.end_anim_timer)
        secs = max(1, min(99, int(round(self.elapsed))))
        digits = f"{secs:02d}"
        self._draw_glyph(uhm, digits[0], 0, 6, (0, 210, 255))
        self._draw_glyph(uhm, digits[1], 4, 6, (0, 255, 195))

    def _render_time_up(self, uhm: UnicornHATMini) -> None:
        # Pulsing red warning shoulders + "L0".."L3" completed lap readout
        pulse = 0.4 + 0.6 * abs(((self.end_anim_timer * 2.0) % 2.0) - 1.0)
        red = int(200 * pulse)
        for y in range(1, HEIGHT):
            if y % 2 == 1:
                uhm.set_pixel(0, y, red, 0, 0)
                uhm.set_pixel(WIDTH - 1, y, red, 0, 0)

        self._draw_lap_pips(uhm, self.end_anim_timer)
        self._draw_glyph(uhm, "L", 0, 6, (255, 0, 0))
        self._draw_glyph(uhm, str(self.lap), 4, 6, (0, 235, 255))


def build_sound_bank() -> SoundBank:
    """Create the 1976 piezo-inspired arcade SoundBank for Mattel Auto Race."""
    return SoundBank(
        {
            # Subtle 1976 piezo motor pulses stepping up in pitch across Gears 1..4
            "engine_1": make_wav(82.41, 73.42, duration=0.022, volume=0.11, waveform="square"),
            "engine_2": make_wav(110.00, 98.00, duration=0.020, volume=0.12, waveform="square"),
            "engine_3": make_wav(146.83, 130.81, duration=0.019, volume=0.13, waveform="square"),
            "engine_4": make_wav(196.00, 174.61, duration=0.018, volume=0.14, waveform="square"),
            # Steering & 4-speed gearbox shifts
            "steer": make_wav(330.0, 420.0, duration=0.028, volume=0.18, waveform="triangle"),
            "shift_up_2": make_wav(260.0, 370.0, duration=0.048, volume=0.23, waveform="synth"),
            "shift_up_3": make_wav(350.0, 495.0, duration=0.048, volume=0.25, waveform="synth"),
            "shift_up_4": make_wav(470.0, 680.0, duration=0.055, volume=0.27, waveform="synth"),
            "shift_down": make_wav(420.0, 250.0, duration=0.048, volume=0.22, waveform="triangle"),
            # Collisions, laps, low-time warning & finish fanfares
            "crash": make_sequence(
                [(190.0, 95.0, 0.075), (125.0, 62.0, 0.15)],
                gap=0.005,
                volume=0.34,
                waveform="square",
            ),
            "lap": make_sequence(
                [(523.25, 0.045), (659.25, 0.045), (783.99, 0.095)],
                gap=0.006,
                volume=0.28,
                waveform="synth",
            ),
            "low_time": make_wav(880.0, 880.0, duration=0.038, volume=0.20, waveform="square"),
            "win": make_sequence(
                [
                    (523.25, 0.055),
                    (659.25, 0.055),
                    (783.99, 0.055),
                    (1046.50, 0.070),
                    (783.99, 0.055),
                    (1046.50, 0.160),
                ],
                gap=0.008,
                volume=0.32,
                waveform="synth",
            ),
            "time_up": make_sequence(
                [(392.0, 293.66, 0.10), (261.63, 146.83, 0.20)],
                gap=0.008,
                volume=0.32,
                waveform="square",
            ),
            "ready": make_wav(440.0, 660.0, duration=0.06, volume=0.24, waveform="synth"),
        }
    )


def main() -> None:
    uhm = create_display(rotation=90)  # Vertical 7x17 handheld orientation!
    pacer = DisplayPacer(uhm)

    sfx = build_sound_bank()
    game = AutoRaceGame(on_sound=sfx.play)

    button_a = Button(PIN_A)
    button_b = Button(PIN_B)
    button_x = Button(PIN_X)
    button_y = Button(PIN_Y)

    button_a.when_pressed = game.steer_left
    button_b.when_pressed = game.steer_right
    button_x.when_pressed = game.gear_up
    button_y.when_pressed = game.gear_down

    print(
        f"Mattel Auto Race (7x17 Handheld) running! [audio: {sfx.backend}]\n"
        "  [A / Left]  Steer Left    |  [B / Right] Steer Right\n"
        "  [X / Up]    Gear Up (1-4) |  [Y / Down]  Gear Down\n"
        "  Complete 4 laps before the shoulder timer bar runs out!"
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
