"""YouTube intro build-up animation for the Unicorn HAT Mini Simulator.

Animates the simulator UI assembling piece by piece at 60 FPS:
  1. Studio background -> Tactile buttons A, B, X, Y pop in & test-pulse
  2. A single center LED appears and ignites
  3. Expands horizontally to 17x1, then vertically to the full 17x7 matrix
  4. PCB body, gold mounting holes, and silkscreen typography assemble
  5. Full simulator comes alive with a rainbow wave + corner button presses

Usage:
  Live preview window (press R to replay, Space to pause, Esc to quit):
      uv run python examples/intro_animation.py

  Export crisp 1080p 60 FPS MP4 video (requires ffmpeg):
      uv run python examples/intro_animation.py --export docs/intro_build.mp4
"""

from __future__ import annotations

import argparse
import array
import colorsys
import io
import math
import os
import shutil
import subprocess
import sys
import tempfile
import wave
from dataclasses import dataclass
from pathlib import Path

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

import pygame

FPS = 60
DURATION_SEC = 12.6
TOTAL_FRAMES = int(FPS * DURATION_SEC)

PHYSICAL_COLS = 17
PHYSICAL_ROWS = 7

# Palette (matches simulator/_unicorn_sim/renderer.py)
STUDIO_BG = (12, 14, 20)
DOT_GRID_COLOR = (24, 28, 38)
PCB_COLOR = (24, 27, 34)
PCB_BORDER_COLOR = (52, 58, 72)
BLUEPRINT_CYAN = (72, 186, 245)
MOUNT_RING_COLOR = (196, 164, 92)
LED_OFF_COLOR = (38, 42, 52)
LED_BEZEL_COLOR = (54, 59, 72)
TEXT_PRIMARY = (224, 230, 242)
TEXT_MUTED = (132, 142, 164)
ACCENT_PRESSED = (90, 200, 250)


# --- Easing helpers ---


def clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


def progress(t: float, start: float, duration: float) -> float:
    if duration <= 0:
        return 1.0 if t >= start else 0.0
    return clamp01((t - start) / duration)


def ease_out_cubic(p: float) -> float:
    p = clamp01(p)
    return 1.0 - (1.0 - p) ** 3


def ease_in_out_cubic(p: float) -> float:
    p = clamp01(p)
    if p < 0.5:
        return 4.0 * p * p * p
    return 1.0 - ((-2.0 * p + 2.0) ** 3) / 2.0


def ease_out_back(p: float, overshoot: float = 1.65) -> float:
    p = clamp01(p)
    if p == 0.0:
        return 0.0
    if p == 1.0:
        return 1.0
    c3 = overshoot + 1.0
    return 1.0 + c3 * ((p - 1.0) ** 3) + overshoot * ((p - 1.0) ** 2)


def pulse_bell(t: float, start: float, duration: float) -> float:
    """Smooth 0 -> 1 -> 0 bell pulse over [start, start + duration]."""
    p = progress(t, start, duration)
    if p <= 0.0 or p >= 1.0:
        return 0.0
    return math.sin(p * math.pi)


def lerp_color(
    c1: tuple[int, int, int], c2: tuple[int, int, int], p: float
) -> tuple[int, int, int]:
    p = clamp01(p)
    return (
        int(round(c1[0] + (c2[0] - c1[0]) * p)),
        int(round(c1[1] + (c2[1] - c1[1]) * p)),
        int(round(c1[2] + (c2[2] - c1[2]) * p)),
    )


def hsv_rgb(h: float, s: float, v: float) -> tuple[int, int, int]:
    r, g, b = colorsys.hsv_to_rgb(h % 1.0, clamp01(s), clamp01(v))
    return (int(round(r * 255)), int(round(g * 255)), int(round(b * 255)))


def apply_perceptual_brightness(
    rgb: tuple[int, int, int], brightness: float = 0.2
) -> tuple[int, int, int]:
    r, g, b = rgb
    if brightness <= 0.0 or (r == 0 and g == 0 and b == 0):
        return (0, 0, 0)
    scale = 0.50 + 0.50 * (brightness**0.5)
    return (
        min(255, int(round(r * scale))),
        min(255, int(round(g * scale))),
        min(255, int(round(b * scale))),
    )


def load_crisp_font(
    candidates: list[str], size: int, bold: bool = False
) -> pygame.font.Font:
    for path in candidates:
        if os.path.isfile(path):
            try:
                font = pygame.font.Font(path, size)
                font.set_bold(bold)
                return font
            except OSError:
                continue
    try:
        return pygame.font.SysFont("Helvetica Neue, Arial", size, bold=bold)
    except OSError:
        font = pygame.font.Font(None, int(size * 1.35))
        font.set_bold(bold)
        return font


def create_glow_kernel(radius: int) -> pygame.Surface:
    size = radius * 2
    surf = pygame.Surface((size, size))
    center = radius - 0.5
    for x in range(size):
        for y in range(size):
            dist = ((x - center) ** 2 + (y - center) ** 2) ** 0.5 / radius
            if dist < 1.0:
                intensity = int(76 * ((1.0 - dist) ** 2.2))
                surf.set_at((x, y), (intensity, intensity, intensity))
    return surf


# --- Procedural Stereo Sound Effects Synthesizer (48 kHz 16-bit PCM) ---

SAMPLE_RATE = 48000


def _pan_gains(pan: float) -> tuple[float, float]:
    """Constant-power stereo panning for `pan` in [-1.0 (left), +1.0 (right)]."""
    angle = (max(-1.0, min(1.0, pan)) + 1.0) * (math.pi / 4.0)
    return math.cos(angle), math.sin(angle)


def _mix_grain(
    left: array.array[float],
    right: array.array[float],
    start_sec: float,
    samples: list[float],
    pan: float = 0.0,
) -> None:
    idx0 = int(round(start_sec * SAMPLE_RATE))
    if idx0 >= len(left):
        return
    gl, gr = _pan_gains(pan)
    end = min(len(left), idx0 + len(samples))
    for i in range(max(0, idx0), end):
        s = samples[i - idx0]
        left[i] += s * gl
        right[i] += s * gr


def _synth_pop(f0: float, f1: float, dur: float, amp: float) -> list[float]:
    """Warm pitch-swept sine/triangle pop for UI elements appearing."""
    n = int(SAMPLE_RATE * dur)
    out = [0.0] * n
    phase = 0.0
    two_pi = 2.0 * math.pi
    for i in range(n):
        u = i / max(1, n - 1)
        freq = f0 + (f1 - f0) * (u**0.55)
        phase += two_pi * freq / SAMPLE_RATE
        env = math.sin(min(1.0, u / 0.12) * (math.pi / 2.0)) * ((1.0 - u) ** 2.2)
        out[i] = amp * env * (0.82 * math.sin(phase) + 0.18 * math.sin(2.0 * phase))
    return out


def _synth_tactile_click(chime_hz: float, amp: float = 0.24) -> list[float]:
    """Crisp mechanical micro-switch click paired with a soft glassy UI chime."""
    dur = 0.095
    n = int(SAMPLE_RATE * dur)
    out = [0.0] * n
    two_pi = 2.0 * math.pi
    for i in range(n):
        t = i / SAMPLE_RATE
        # 6ms filtered mechanical snap transient
        click_env = math.exp(-t / 0.0022)
        click = 0.55 * click_env * (
            math.sin(two_pi * 1850.0 * t) + 0.6 * math.sin(two_pi * 3100.0 * t)
        )
        # Soft tonal confirmation blip
        tone_env = (1.0 - math.exp(-t / 0.003)) * math.exp(-t / 0.024)
        tone = 0.65 * tone_env * (
            math.sin(two_pi * chime_hz * t) + 0.22 * math.sin(two_pi * chime_hz * 2.0 * t)
        )
        out[i] = amp * (click + tone)
    return out


def _synth_bell_note(
    freq: float, dur: float, amp: float, attack: float = 0.006
) -> list[float]:
    """Crystalline sine + 2nd/3rd harmonic bell tone."""
    n = int(SAMPLE_RATE * dur)
    out = [0.0] * n
    two_pi = 2.0 * math.pi
    for i in range(n):
        t = i / SAMPLE_RATE
        u = i / max(1, n - 1)
        att = min(1.0, t / max(0.0005, attack))
        env = att * math.exp(-t / (dur * 0.32)) * (1.0 - u**4)
        s = (
            0.78 * math.sin(two_pi * freq * t)
            + 0.17 * math.sin(two_pi * (freq * 2.0) * t)
            + 0.05 * math.sin(two_pi * (freq * 3.0) * t)
        )
        out[i] = amp * env * s
    return out


def synthesize_intro_wav_bytes(duration_sec: float = DURATION_SEC) -> bytes:
    """Generate frame-accurate 48 kHz stereo WAV bytes matching IntroAnimator."""
    total_samples = int(round(duration_sec * SAMPLE_RATE))
    left = array.array("f", [0.0]) * total_samples
    right = array.array("f", [0.0]) * total_samples

    # Phase 1: Buttons A, B, X, Y pop-in + test clicks
    btn_events = [
        (0.40, -0.55, 261.63, 783.99),   # A (Left, C4 -> G5 chime)
        (0.76, -0.55, 293.66, 880.00),   # B (Left, D4 -> A5 chime)
        (1.12, +0.55, 329.63, 987.77),   # X (Right, E4 -> B5 chime)
        (1.48, +0.55, 392.00, 1174.66),  # Y (Right, G4 -> D6 chime)
    ]
    for appear_t, pan, pop_hz, chime_hz in btn_events:
        _mix_grain(left, right, appear_t, _synth_pop(pop_hz * 0.65, pop_hz * 1.35, 0.065, 0.24), pan)
        _mix_grain(left, right, appear_t + 0.34, _synth_tactile_click(chime_hz, 0.22), pan)

    # Phase 2: Single center pixel pop (2.30s) + warm sonar ignition (2.80s)
    _mix_grain(left, right, 2.30, _synth_pop(340.0, 523.25, 0.070, 0.25), 0.0)
    for freq, amp in ((523.25, 0.20), (783.99, 0.14), (1318.51, 0.09)):
        _mix_grain(left, right, 2.80, _synth_bell_note(freq, 1.05, amp, attack=0.010), 0.0)

    # Phase 3a: Horizontal 17x1 expansion (8 symmetric steps outward)
    horiz_scale = [523.25, 587.33, 659.25, 783.99, 880.00, 987.77, 1174.66, 1318.51]
    for dx in range(1, 9):
        t_step = 3.90 + (dx - 1) * 0.09 + 0.04
        note = _synth_bell_note(horiz_scale[dx - 1], 0.22, 0.11, attack=0.004)
        pan_mag = (dx / 8.0) * 0.62
        _mix_grain(left, right, t_step, note, -pan_mag)
        _mix_grain(left, right, t_step, note, +pan_mag)

    # Phase 3b: Vertical expansion into full 17x7 matrix (3 row-pair waves)
    vert_chords = [
        (4.90, (349.23, 440.00, 523.25, 659.25)),  # Fmaj7
        (5.14, (392.00, 493.88, 587.33, 783.99)),  # G6
        (5.38, (261.63, 392.00, 493.88, 587.33, 783.99)),  # Cmaj9
    ]
    for t_wave, freqs in vert_chords:
        for idx, freq in enumerate(freqs):
            pan = (idx - (len(freqs) - 1) / 2.0) * 0.22
            _mix_grain(left, right, t_wave, _synth_bell_note(freq, 0.48, 0.09, attack=0.018), pan)

    # Phase 4: PCB weighty sub-thump (6.05s), 4 gold mounting holes (6.48s+), silkscreen shimmer (6.85s)
    _mix_grain(left, right, 6.05, _synth_pop(115.0, 48.0, 0.22, 0.30), 0.0)
    hole_pans = [-0.60, +0.60, -0.60, +0.60]
    hole_freqs = [1046.50, 1174.66, 1318.51, 1567.98]
    for idx, (pan, h_freq) in enumerate(zip(hole_pans, hole_freqs)):
        t_hole = 6.48 + idx * 0.10
        _mix_grain(left, right, t_hole, _synth_tactile_click(h_freq, 0.15), pan)
    for freq, pan in ((659.25, -0.3), (987.77, 0.0), (1318.51, +0.3)):
        _mix_grain(left, right, 6.85, _synth_bell_note(freq, 0.45, 0.07, attack=0.03), pan)

    # Phase 5a: 119-pixel sequential scan (7.45s -> 9.43s, 1 pixel per 60fps frame)
    # Smooth rising pentatonic/harmonic telemetry grains sweeping left->right per row!
    scan_start = 7.45
    grain_dur = 0.022
    grain_n = int(SAMPLE_RATE * grain_dur)
    two_pi = 2.0 * math.pi
    for idx in range(PHYSICAL_COLS * PHYSICAL_ROWS):
        px = idx % PHYSICAL_COLS
        py = idx // PHYSICAL_COLS
        t_px = scan_start + idx / FPS
        # Glide upward across all 119 pixels from C4 (261 Hz) to C6 (1046 Hz)
        freq = 261.63 * (2.0 ** (2.0 * idx / 118.0))
        pan = ((px - 8.0) / 8.0) * 0.65
        # Slightly accent column 0 of each new row
        amp = 0.135 if px == 0 else 0.095
        grain = [
            amp
            * (math.sin(math.pi * (i / max(1, grain_n - 1))) ** 1.8)
            * (
                0.85 * math.sin(two_pi * freq * (i / SAMPLE_RATE))
                + 0.15 * math.sin(two_pi * freq * 2.0 * (i / SAMPLE_RATE))
            )
            for i in range(grain_n)
        ]
        _mix_grain(left, right, t_px, grain, pan)

    # Phase 5b: Warm polysynth Cmaj9 chord swell on rainbow bloom (9.58s -> 12.55s)
    pad_start = 9.58
    pad_dur = duration_sec - pad_start
    pad_n = int(SAMPLE_RATE * pad_dur)
    pad_voices = [
        (130.81, 0.0, 0.11),    # C3 bass center
        (196.00, -0.25, 0.08),  # G3
        (329.63, +0.30, 0.075), # E4
        (392.00, -0.45, 0.070), # G4
        (493.88, +0.45, 0.065), # B4
        (587.33, 0.0, 0.060),   # D5
    ]
    for freq, pan, amp in pad_voices:
        gl, gr = _pan_gains(pan)
        idx0 = int(round(pad_start * SAMPLE_RATE))
        end = min(total_samples, idx0 + pad_n)
        detune_a = freq * 0.9985
        detune_b = freq * 1.0015
        for i in range(idx0, end):
            t = (i - idx0) / SAMPLE_RATE
            u = (i - idx0) / max(1, pad_n - 1)
            att = ease_in_out_cubic(min(1.0, t / 0.55))
            rel = ease_in_out_cubic(min(1.0, (1.0 - u) / 0.22))
            env = att * rel
            sig = 0.5 * (math.sin(two_pi * detune_a * t) + math.sin(two_pi * detune_b * t))
            val = amp * env * sig
            left[i] += val * gl
            right[i] += val * gr

    # Live rainbow demo button presses: A (10.15s), X (10.65s), B (11.15s), Y (11.65s)
    demo_clicks = [
        (10.15, -0.55, 783.99),   # A: G5
        (10.65, +0.55, 880.00),   # X: A5
        (11.15, -0.55, 1046.50),  # B: C6
        (11.65, +0.55, 1318.51),  # Y: E6
    ]
    for t_click, pan, chime_hz in demo_clicks:
        _mix_grain(left, right, t_click, _synth_tactile_click(chime_hz, 0.22), pan)
        _mix_grain(left, right, t_click + 0.01, _synth_bell_note(chime_hz, 0.38, 0.11), pan)

    # Master fade-in/out & peak-safe normalization (-3 dBFS ceiling)
    peak = 1e-6
    for i in range(total_samples):
        peak = max(peak, abs(left[i]), abs(right[i]))
    master_gain = min(1.0, 0.72 / peak)

    fade_in_n = int(0.025 * SAMPLE_RATE)
    fade_out_n = int(0.120 * SAMPLE_RATE)
    pcm = array.array("h", [0]) * (total_samples * 2)

    for i in range(total_samples):
        env = 1.0
        if i < fade_in_n:
            env = i / fade_in_n
        elif i > total_samples - fade_out_n:
            env = (total_samples - i) / fade_out_n
        l_val = math.tanh(left[i] * master_gain * env)
        r_val = math.tanh(right[i] * master_gain * env)
        pcm[2 * i] = int(round(l_val * 32000))
        pcm[2 * i + 1] = int(round(r_val * 32000))

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm.tobytes())
    return buf.getvalue()


@dataclass(frozen=True)
class AnimButton:
    key: str
    label: str
    hint: str
    rect: pygame.Rect
    label_side: str
    appear_time: float


class IntroAnimator:
    """Renders deterministic frames of the emulator build-up sequence."""

    def __init__(self, width: int = 1920, height: int = 1080) -> None:
        self.width = width
        self.height = height

        # Scale simulator geometry cleanly to fit 16:9 canvas with studio margins
        base_pcb_w, base_pcb_h = 872, 382
        scale = min((width * 0.82) / base_pcb_w, (height * 0.68) / base_pcb_h)
        self.scale = scale

        pcb_w = int(round(base_pcb_w * scale))
        pcb_h = int(round(base_pcb_h * scale))
        pcb_x = (width - pcb_w) // 2
        pcb_y = (height - pcb_h) // 2
        self.pcb_rect = pygame.Rect(pcb_x, pcb_y, pcb_w, pcb_h)

        self.cell_pitch = int(round(36 * scale))
        self.led_size = int(round(24 * scale))
        self.led_radius = max(3, int(round(5 * scale)))
        self.glow_radius = max(12, int(round(30 * scale)))

        grid_w = (PHYSICAL_COLS - 1) * self.cell_pitch + self.led_size
        grid_h = (PHYSICAL_ROWS - 1) * self.cell_pitch + self.led_size
        self.grid_origin_x = (width - grid_w) // 2
        self.grid_origin_y = (height - grid_h) // 2 + int(round(4 * scale))
        self.grid_w = grid_w
        self.grid_h = grid_h

        btn_w = int(round(54 * scale))
        btn_h = int(round(42 * scale))
        inset_x = int(round(34 * scale))
        inset_y = int(round(14 * scale))
        left_x = pcb_x + inset_x
        right_x = pcb_x + pcb_w - inset_x - btn_w
        top_y = self.grid_origin_y + inset_y
        bottom_y = self.grid_origin_y + grid_h - btn_h - inset_y

        self.buttons = [
            AnimButton(
                "A",
                "A",
                "A / W",
                pygame.Rect(left_x, top_y, btn_w, btn_h),
                "right",
                0.40,
            ),
            AnimButton(
                "B",
                "B",
                "B / S",
                pygame.Rect(left_x, bottom_y, btn_w, btn_h),
                "right",
                0.76,
            ),
            AnimButton(
                "X",
                "X",
                "X / Up",
                pygame.Rect(right_x, top_y, btn_w, btn_h),
                "left",
                1.12,
            ),
            AnimButton(
                "Y",
                "Y",
                "Y / Dn",
                pygame.Rect(right_x, bottom_y, btn_w, btn_h),
                "left",
                1.48,
            ),
        ]

        sans_candidates = [
            "/System/Library/Fonts/Avenir Next.ttc",
            "/System/Library/Fonts/HelveticaNeue.ttc",
            "/System/Library/Fonts/Helvetica.ttc",
        ]
        mono_candidates = [
            "/System/Library/Fonts/SFNSMono.ttf",
            "/System/Library/Fonts/Menlo.ttc",
            "/System/Library/Fonts/Courier.ttc",
        ]

        self.font_title = load_crisp_font(
            sans_candidates, max(14, int(round(17 * scale))), bold=True
        )
        self.font_btn = load_crisp_font(
            sans_candidates, max(13, int(round(16 * scale))), bold=True
        )
        self.font_hint = load_crisp_font(
            mono_candidates, max(11, int(round(12 * scale))), bold=False
        )

        self.glow_kernel = create_glow_kernel(self.glow_radius)

        # Pre-render static studio dot-grid background for fast 60 FPS blitting
        self.bg_surface = pygame.Surface((width, height))
        self.bg_surface.fill(STUDIO_BG)
        step = max(24, int(round(28 * scale)))
        offset_x = (width % step) // 2
        offset_y = (height % step) // 2
        for gx in range(offset_x, width, step):
            for gy in range(offset_y, height, step):
                pygame.draw.circle(self.bg_surface, DOT_GRID_COLOR, (gx, gy), 1)

    def _led_appear_time(self, px: int, py: int) -> float:
        """Choreograph 1 pixel -> center 17x1 row -> full 17x7 grid."""
        center_x, center_y = 8, 3
        dx = abs(px - center_x)
        dy = abs(py - center_y)

        if dx == 0 and dy == 0:
            return 2.30  # Phase 2: The single center pixel!
        if dy == 0:
            # Phase 3a: Expand outward left & right along center row (3.90s -> 4.62s)
            return 3.90 + (dx - 1) * 0.09
        # Phase 3b: Expand rows up & down with slight horizontal wave (4.85s -> 5.75s)
        return 4.85 + (dy - 1) * 0.24 + dx * 0.032

    def _active_demo_buttons(self, t: float) -> dict[str, float]:
        """Return press intensity [0..1] for each button at time `t`."""
        presses: dict[str, float] = {}
        demo_schedule = {
            "A": 10.15,
            "X": 10.65,
            "B": 11.15,
            "Y": 11.65,
        }
        for btn in self.buttons:
            # Initial test-click right after button pops in
            p_intro = pulse_bell(t, btn.appear_time + 0.34, 0.28)
            # Payoff live demo click during rainbow wave
            p_demo = pulse_bell(t, demo_schedule[btn.key], 0.42)
            presses[btn.key] = max(p_intro, p_demo)
        return presses

    def _led_rgb_at(
        self, px: int, py: int, t: float, appear_t: float, presses: dict[str, float]
    ) -> tuple[int, int, int]:
        """Compute raw RGB color of pixel `(px, py)` at timestamp `t`."""
        # 1. Single center pixel ignition during Phase 2 / 3a
        if px == 8 and py == 3 and 2.80 <= t < 6.20:
            ignite = ease_out_cubic(progress(t, 2.80, 0.35))
            fade_to_grid = 1.0 - ease_in_out_cubic(progress(t, 5.75, 0.45))
            pulse = 0.82 + 0.18 * math.sin((t - 2.80) * 7.0)
            v = ignite * fade_to_grid * pulse
            return lerp_color((0, 0, 0), (190, 240, 255), v)

        # 2. Brief birth-spark ripple as each new pixel spawns in Phase 3
        if t < 6.30:
            spark = pulse_bell(t, appear_t + 0.06, 0.42)
            if spark > 0.0:
                hue = 0.52 + (abs(px - 8) / 16.0) * 0.18 + (abs(py - 3) / 6.0) * 0.08
                return hsv_rgb(hue, 0.72, spark * 0.95)
            return (0, 0, 0)

        # 3. Phase 5a (7.45s -> 9.55s): Rapid pixel-by-pixel POST scan (1 pixel per frame!)
        scan_start = 7.45
        if scan_start <= t < 9.58:
            idx = py * PHYSICAL_COLS + px  # 0..118 row-by-row
            pixel_on_t = scan_start + idx / FPS
            dt = t - pixel_on_t
            flash_window = 0.14  # Split-second activation glow + short comet tail
            if 0.0 <= dt <= flash_window:
                decay = (1.0 - dt / flash_window) ** 1.6
                # Crisp white-cyan head fading through electric cyan
                head = clamp01(1.0 - dt / 0.03)
                tail_rgb = hsv_rgb(0.53 + (idx / 119.0) * 0.12, 0.75, decay)
                return lerp_color(tail_rgb, (255, 255, 255), head)
            return (0, 0, 0)

        # 4. Phase 5b (9.58s+): Full rainbow wave + interactive button corner zones
        if t >= 9.58:
            wave_fade = ease_in_out_cubic(progress(t, 9.58, 0.60))
            hue = (
                (px / PHYSICAL_COLS) * 0.65
                + (py / PHYSICAL_ROWS) * 0.15
                + (t - 9.58) * 0.42
            )
            base_rgb = hsv_rgb(hue, 0.85, 0.90 * wave_fade)

            # Overlay white corner blocks when simulated buttons fire
            corner_boost = 0.0
            if px < 4 and py < 3:
                corner_boost = presses["A"]
            elif px < 4 and py >= PHYSICAL_ROWS - 3:
                corner_boost = presses["B"]
            elif px >= PHYSICAL_COLS - 4 and py < 3:
                corner_boost = presses["X"]
            elif px >= PHYSICAL_COLS - 4 and py >= PHYSICAL_ROWS - 3:
                corner_boost = presses["Y"]

            if corner_boost > 0.0:
                return lerp_color(base_rgb, (255, 255, 255), corner_boost)
            return base_rgb

        return (0, 0, 0)

    def render_frame(self, surface: pygame.Surface, t: float) -> None:
        """Render the exact animation state at timestamp `t` (seconds)."""
        surface.blit(self.bg_surface, (0, 0))
        s = self.scale
        presses = self._active_demo_buttons(t)

        # Subtle center blueprint reticle during early build (fades out once PCB arrives)
        reticle_alpha = int(
            55
            * ease_out_cubic(progress(t, 0.10, 0.35))
            * (1.0 - ease_in_out_cubic(progress(t, 5.90, 0.50)))
        )
        if reticle_alpha > 0:
            overlay = pygame.Surface((self.width, self.height), pygame.SRCALPHA)
            cx = self.grid_origin_x + 8 * self.cell_pitch + self.led_size // 2
            cy = self.grid_origin_y + 3 * self.cell_pitch + self.led_size // 2
            arm = int(round(36 * s))
            pygame.draw.line(
                overlay,
                (*BLUEPRINT_CYAN, reticle_alpha),
                (cx - arm, cy),
                (cx + arm, cy),
                max(1, int(round(1 * s))),
            )
            pygame.draw.line(
                overlay,
                (*BLUEPRINT_CYAN, reticle_alpha),
                (cx, cy - arm),
                (cx, cy + arm),
                max(1, int(round(1 * s))),
            )
            surface.blit(overlay, (0, 0))

        # --- Phase 4: PCB Body & Mounting Holes (6.05s+) ---
        pcb_p = progress(t, 6.05, 0.70)
        if pcb_p > 0.0:
            pcb_ease = ease_out_cubic(pcb_p)
            cur_w = int(round(self.pcb_rect.width * (0.92 + 0.08 * pcb_ease)))
            cur_h = int(round(self.pcb_rect.height * (0.92 + 0.08 * pcb_ease)))
            cur_rect = pygame.Rect(0, 0, cur_w, cur_h)
            cur_rect.center = self.pcb_rect.center
            radius = int(round(24 * s))

            pcb_layer = pygame.Surface((self.width, self.height), pygame.SRCALPHA)
            body_alpha = int(round(255 * pcb_ease))
            pygame.draw.rect(
                pcb_layer, (*PCB_COLOR, body_alpha), cur_rect, border_radius=radius
            )

            # Border transitions from bright blueprint cyan to sleek slate bezel
            border_tint = lerp_color(
                BLUEPRINT_CYAN,
                PCB_BORDER_COLOR,
                ease_in_out_cubic(progress(t, 6.35, 0.65)),
            )
            pygame.draw.rect(
                pcb_layer,
                (*border_tint, body_alpha),
                cur_rect,
                width=max(2, int(round(2 * s))),
                border_radius=radius,
            )
            surface.blit(pcb_layer, (0, 0))

            # 4 gold-ringed mounting holes stamp into corners
            hole_inset = int(round(24 * s))
            corners = [
                (self.pcb_rect.left + hole_inset, self.pcb_rect.top + hole_inset),
                (self.pcb_rect.right - hole_inset, self.pcb_rect.top + hole_inset),
                (self.pcb_rect.left + hole_inset, self.pcb_rect.bottom - hole_inset),
                (self.pcb_rect.right - hole_inset, self.pcb_rect.bottom - hole_inset),
            ]
            for idx, (hx, hy) in enumerate(corners):
                hp = progress(t, 6.48 + idx * 0.10, 0.34)
                if hp > 0.0:
                    h_scale = max(0.0, ease_out_back(hp, overshoot=1.8))
                    outer_r = max(1, int(round(13 * s * h_scale)))
                    inner_r = max(1, int(round(8 * s * h_scale)))
                    pygame.draw.circle(surface, MOUNT_RING_COLOR, (hx, hy), outer_r)
                    if inner_r < outer_r:
                        pygame.draw.circle(surface, STUDIO_BG, (hx, hy), inner_r)

            # Silkscreen header & status bar slide/fade into place
            text_p = ease_out_cubic(progress(t, 6.85, 0.55))
            if text_p > 0.0:
                slide = int(round((1.0 - text_p) * 10 * s))
                title_surf = self.font_title.render(
                    "UNICORN HAT MINI", True, TEXT_PRIMARY
                )
                title_surf.set_alpha(int(round(255 * text_p)))
                surface.blit(
                    title_surf,
                    (
                        self.width // 2 - title_surf.get_width() // 2,
                        self.pcb_rect.top + int(round(18 * s)) - slide,
                    ),
                )

                footer = (
                    "17x7 RGB  |  Brightness: 0.20  |  "
                    "Keys: [A/W] [B/S]  [X/Up] [Y/Dn]  |  Click buttons  |  Esc: Quit"
                )
                footer_surf = self.font_hint.render(footer, True, TEXT_MUTED)
                footer_surf.set_alpha(int(round(255 * text_p)))
                surface.blit(
                    footer_surf,
                    (
                        self.width // 2 - footer_surf.get_width() // 2,
                        self.pcb_rect.bottom - int(round(28 * s)) + slide,
                    ),
                )

        # --- Phase 2 & 3: Single Pixel -> 17x7 LED Matrix ---
        # Pass 1: Additive radial bloom for lit LEDs
        glow_half = self.glow_kernel.get_width() // 2
        active_leds: list[tuple[int, int, float, tuple[int, int, int]]] = []

        for px in range(PHYSICAL_COLS):
            for py in range(PHYSICAL_ROWS):
                appear_t = self._led_appear_time(px, py)
                lp = progress(t, appear_t, 0.34)
                if lp <= 0.0:
                    continue
                overshoot = 2.1 if (px == 8 and py == 3) else 1.55
                led_scale = max(0.05, ease_out_back(lp, overshoot=overshoot))
                raw_rgb = self._led_rgb_at(px, py, t, appear_t, presses)
                lit_rgb = apply_perceptual_brightness(raw_rgb, 0.20)
                active_leds.append((px, py, led_scale, lit_rgb))

                if lit_rgb != (0, 0, 0):
                    cx = self.grid_origin_x + px * self.cell_pitch + self.led_size // 2
                    cy = self.grid_origin_y + py * self.cell_pitch + self.led_size // 2
                    tinted = self.glow_kernel.copy()
                    tinted.fill(lit_rgb, special_flags=pygame.BLEND_RGB_MULT)
                    surface.blit(
                        tinted,
                        (cx - glow_half, cy - glow_half),
                        special_flags=pygame.BLEND_RGB_ADD,
                    )

        # Expanding ring pulse when the single center pixel first ignites
        ring_p = progress(t, 2.82, 0.70)
        if 0.0 < ring_p < 1.0:
            ring_layer = pygame.Surface((self.width, self.height), pygame.SRCALPHA)
            cx = self.grid_origin_x + 8 * self.cell_pitch + self.led_size // 2
            cy = self.grid_origin_y + 3 * self.cell_pitch + self.led_size // 2
            ring_r = int(round((14 + 58 * ease_out_cubic(ring_p)) * s))
            ring_alpha = int(round(190 * (1.0 - ring_p)))
            pygame.draw.circle(
                ring_layer,
                (*ACCENT_PRESSED, ring_alpha),
                (cx, cy),
                ring_r,
                width=max(2, int(round(2 * s))),
            )
            surface.blit(ring_layer, (0, 0))

        # Pass 2: Crisp SMD LED packages
        for px, py, led_scale, lit_rgb in active_leds:
            cx = self.grid_origin_x + px * self.cell_pitch + self.led_size // 2
            cy = self.grid_origin_y + py * self.cell_pitch + self.led_size // 2
            cur_size = max(2, int(round(self.led_size * led_scale)))
            led_rect = pygame.Rect(0, 0, cur_size, cur_size)
            led_rect.center = (cx, cy)
            cur_radius = max(2, int(round(self.led_radius * led_scale)))

            if lit_rgb == (0, 0, 0):
                pygame.draw.rect(
                    surface, LED_OFF_COLOR, led_rect, border_radius=cur_radius
                )
                pygame.draw.rect(
                    surface,
                    LED_BEZEL_COLOR,
                    led_rect,
                    width=max(1, int(round(1 * s))),
                    border_radius=cur_radius,
                )
            else:
                pkg_rgb = (
                    max(LED_OFF_COLOR[0], lit_rgb[0]),
                    max(LED_OFF_COLOR[1], lit_rgb[1]),
                    max(LED_OFF_COLOR[2], lit_rgb[2]),
                )
                pygame.draw.rect(surface, pkg_rgb, led_rect, border_radius=cur_radius)
                inset = max(4, int(round(10 * s * led_scale)))
                if cur_size > inset + 2 and max(lit_rgb) > 48:
                    hot = (
                        min(255, pkg_rgb[0] + 45),
                        min(255, pkg_rgb[1] + 45),
                        min(255, pkg_rgb[2] + 45),
                    )
                    inner = led_rect.inflate(-inset, -inset)
                    pygame.draw.rect(
                        surface,
                        hot,
                        inner,
                        border_radius=max(2, int(round(3 * s * led_scale))),
                    )

        # --- Phase 1: Tactile Buttons A, B, X, Y ---
        for btn in self.buttons:
            bp = progress(t, btn.appear_time, 0.36)
            if bp <= 0.0:
                continue

            b_scale = max(0.05, ease_out_back(bp, overshoot=1.7))
            press_amt = presses[btn.key]
            is_pressed = press_amt > 0.25

            cur_w = max(4, int(round(btn.rect.width * b_scale)))
            cur_h = max(4, int(round(btn.rect.height * b_scale)))
            rect = pygame.Rect(0, 0, cur_w, cur_h)
            rect.center = btn.rect.center

            housing_color = lerp_color((165, 174, 190), ACCENT_PRESSED, press_amt)
            cap_color = lerp_color((30, 34, 42), (18, 56, 82), press_amt)

            # Gold solder pads
            pad_w = max(2, int(round(32 * s * b_scale)))
            pad_h = max(2, int(round(4 * s * b_scale)))
            pad_top = pygame.Rect(
                rect.centerx - pad_w // 2,
                rect.top - max(1, int(round(3 * s * b_scale))),
                pad_w,
                pad_h,
            )
            pad_bot = pygame.Rect(
                rect.centerx - pad_w // 2,
                rect.bottom - max(1, int(round(1 * s * b_scale))),
                pad_w,
                pad_h,
            )
            pygame.draw.rect(
                surface,
                MOUNT_RING_COLOR,
                pad_top,
                border_radius=max(1, int(round(2 * s))),
            )
            pygame.draw.rect(
                surface,
                MOUNT_RING_COLOR,
                pad_bot,
                border_radius=max(1, int(round(2 * s))),
            )

            btn_radius = max(2, int(round(8 * s * b_scale)))
            pygame.draw.rect(surface, housing_color, rect, border_radius=btn_radius)
            pygame.draw.rect(
                surface,
                (88, 96, 112),
                rect,
                width=max(1, int(round(2 * s))),
                border_radius=btn_radius,
            )

            cap_r = max(
                2, int(round((12.0 - 1.2 * press_amt) * s * b_scale))
            )
            pygame.draw.circle(surface, cap_color, rect.center, cap_r)
            if is_pressed:
                pygame.draw.circle(
                    surface,
                    ACCENT_PRESSED,
                    rect.center,
                    cap_r,
                    width=max(1, int(round(2 * s))),
                )

            # Labels fade in cleanly right as the switch settles
            lbl_alpha = int(
                round(255 * ease_out_cubic(progress(t, btn.appear_time + 0.14, 0.25)))
            )
            if lbl_alpha > 0:
                lbl_color = lerp_color(TEXT_PRIMARY, ACCENT_PRESSED, press_amt)
                lbl_surf = self.font_btn.render(btn.label, True, lbl_color)
                lbl_surf.set_alpha(lbl_alpha)
                hint_surf = self.font_hint.render(btn.hint, True, TEXT_MUTED)
                hint_surf.set_alpha(lbl_alpha)

                gap = int(round(8 * s))
                if btn.label_side == "right":
                    lx = btn.rect.left - lbl_surf.get_width() - gap
                else:
                    lx = btn.rect.right + gap
                ly = btn.rect.centery - lbl_surf.get_height() // 2
                surface.blit(lbl_surf, (lx, ly))

                hx = btn.rect.centerx - hint_surf.get_width() // 2
                hy = btn.rect.bottom + int(round(7 * s))
                surface.blit(hint_surf, (hx, hy))


def export_mp4(
    output_path: Path,
    width: int,
    height: int,
    wav_output_path: Path | None = None,
) -> int:
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        print("Error: ffmpeg is required for --export but was not found on PATH.", file=sys.stderr)
        return 1

    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    pygame.init()
    surface = pygame.Surface((width, height))
    animator = IntroAnimator(width=width, height=height)

    print("Synthesizing stereo 48 kHz sound effects track...")
    wav_bytes = synthesize_intro_wav_bytes(DURATION_SEC)
    if wav_output_path is not None:
        wav_output_path.parent.mkdir(parents=True, exist_ok=True)
        wav_output_path.write_bytes(wav_bytes)
        print(f"Saved standalone WAV stem: {wav_output_path}")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp_wav:
        tmp_wav.write(wav_bytes)
        tmp_wav_path = Path(tmp_wav.name)

    cmd = [
        ffmpeg_bin,
        "-y",
        "-f",
        "rawvideo",
        "-vcodec",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{width}x{height}",
        "-r",
        str(FPS),
        "-i",
        "-",
        "-i",
        str(tmp_wav_path),
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-crf",
        "16",
        "-preset",
        "medium",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-shortest",
        "-movflags",
        "+faststart",
        str(output_path),
    ]

    print(f"Rendering {TOTAL_FRAMES} frames ({DURATION_SEC:.1f}s @ {FPS} FPS, {width}x{height})...")
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None

    try:
        for frame_idx in range(TOTAL_FRAMES):
            t = frame_idx / FPS
            animator.render_frame(surface, t)
            raw_bytes = pygame.image.tobytes(surface, "RGB")
            proc.stdin.write(raw_bytes)
        proc.stdin.close()
    except BrokenPipeError:
        pass

    stderr_out = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
    rc = proc.wait()
    tmp_wav_path.unlink(missing_ok=True)
    pygame.quit()

    if rc != 0:
        print(f"ffmpeg failed (exit {rc}):\n{stderr_out}", file=sys.stderr)
        return rc

    size_mb = output_path.stat().st_size / (1024 * 1024)
    print(f"Saved YouTube-ready intro clip (with stereo audio): {output_path} ({size_mb:.2f} MB)")
    return 0


def run_live_window(width: int, height: int) -> int:
    pygame.mixer.pre_init(SAMPLE_RATE, -16, 2, 1024)
    pygame.init()
    pygame.display.set_caption(
        "Unicorn HAT Mini — Intro Animation (R: Replay | Space: Pause | Esc: Quit)"
    )
    screen = pygame.display.set_mode((width, height))
    animator = IntroAnimator(width=width, height=height)
    clock = pygame.time.Clock()

    sound_channel: pygame.mixer.Channel | None = None
    intro_sound: pygame.mixer.Sound | None = None
    try:
        if pygame.mixer.get_init():
            wav_bytes = synthesize_intro_wav_bytes(DURATION_SEC)
            intro_sound = pygame.mixer.Sound(file=io.BytesIO(wav_bytes))
            sound_channel = intro_sound.play()
    except pygame.error:
        intro_sound = None

    frame_idx = 0
    paused = False
    running = True

    while running:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                running = False
            elif event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    running = False
                elif event.key == pygame.K_r:
                    frame_idx = 0
                    paused = False
                    if intro_sound is not None:
                        pygame.mixer.stop()
                        sound_channel = intro_sound.play()
                elif event.key == pygame.K_SPACE:
                    paused = not paused
                    if sound_channel is not None:
                        if paused:
                            sound_channel.pause()
                        else:
                            sound_channel.unpause()

        t = min(frame_idx / FPS, DURATION_SEC)
        animator.render_frame(screen, t)
        pygame.display.flip()

        if not paused and frame_idx < TOTAL_FRAMES:
            frame_idx += 1
        clock.tick(FPS)

    pygame.quit()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Play or export the Unicorn HAT Mini Simulator build-up intro animation."
    )
    parser.add_argument(
        "--export",
        type=Path,
        default=None,
        help="Export animation + stereo audio to an MP4 file via ffmpeg (e.g., docs/intro_build.mp4)",
    )
    parser.add_argument(
        "--export-wav",
        type=Path,
        default=None,
        help="Optional path to also save the standalone 48 kHz stereo WAV SFX stem",
    )
    parser.add_argument(
        "--width",
        type=int,
        default=None,
        help="Canvas width in pixels (defaults to 1920 for --export, 1280 for live window)",
    )
    parser.add_argument(
        "--height",
        type=int,
        default=None,
        help="Canvas height in pixels (defaults to 1080 for --export, 720 for live window)",
    )
    args = parser.parse_args()

    if args.export is not None:
        w = args.width or 1920
        h = args.height or 1080
        return export_mp4(args.export, w, h, wav_output_path=args.export_wav)

    if args.export_wav is not None:
        args.export_wav.parent.mkdir(parents=True, exist_ok=True)
        args.export_wav.write_bytes(synthesize_intro_wav_bytes(DURATION_SEC))
        print(f"Saved standalone WAV stem: {args.export_wav}")
        return 0

    w = args.width or 1280
    h = args.height or 720
    return run_live_window(w, h)


if __name__ == "__main__":
    raise SystemExit(main())
