#!/usr/bin/env python3
"""Simple Unicorn HAT Mini demo: launch pixels across the board with A/B/X/Y.

Starts with a blank 17x7 board. Pressing A or B launches a colored pixel from
the left edge toward the right; pressing X or Y launches one from the right
edge toward the left on a random row, accompanied by synthesized arcade SFX.
"""

import atexit
import io
import math
import os
import random
import shutil
import struct
import subprocess
import tempfile
import time
import wave

from gpiozero import Button
from unicornhatmini import UnicornHATMini


def make_wav(f_start: float, f_end: float, duration: float = 0.09, volume: float = 0.32) -> bytes:
    """Synthesize a tiny 16-bit mono retro synth chirp in memory (stdlib only)."""
    rate = 22050
    n_samples = int(rate * duration)
    pcm = bytearray()
    phase = 0.0
    attack = max(1, int(rate * 0.005))

    for i in range(n_samples):
        t = i / max(1, n_samples - 1)
        freq = f_start + (f_end - f_start) * t
        env = min(1.0, i / attack) * ((1.0 - t) ** 1.5)
        phase += 2.0 * math.pi * freq / rate
        sample = 0.72 * math.sin(phase) + 0.28 * math.sin(3.0 * phase)
        val = int(max(-1.0, min(1.0, sample * env * volume)) * 32767)
        pcm += struct.pack("<h", val)

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(pcm)
    return buf.getvalue()


class SoundBank:
    """Plays in-memory WAV clips via pygame.mixer (Mac sim) or CLI audio (Pi)."""

    def __init__(self, clips: dict[str, bytes]) -> None:
        self._clips = clips
        self._pygame_sounds: dict[str, object] | None = None
        self._cli_player: str | None = None
        self._temp_dir: tempfile.TemporaryDirectory[str] | None = None
        self._wav_paths: dict[str, str] = {}
        self._procs: list[subprocess.Popen[bytes]] = []

    def _init_backend(self) -> None:
        if os.environ.get("UNICORN_SIM_HEADLESS") == "1":
            self._pygame_sounds = {}
            return
        try:
            import pygame

            if not pygame.mixer.get_init():
                pygame.mixer.init(frequency=22050, size=-16, channels=1, buffer=512)
            self._pygame_sounds = {
                name: pygame.mixer.Sound(io.BytesIO(data))
                for name, data in self._clips.items()
            }
            return
        except Exception:
            self._pygame_sounds = {}

        for candidate in ("pw-play", "paplay", "aplay", "afplay"):
            path = shutil.which(candidate)
            if path:
                self._cli_player = path
                self._temp_dir = tempfile.TemporaryDirectory(prefix="uhm_sfx_")
                atexit.register(self._temp_dir.cleanup)
                for name, data in self._clips.items():
                    wav_file = os.path.join(self._temp_dir.name, f"{name}.wav")
                    with open(wav_file, "wb") as f:
                        f.write(data)
                    self._wav_paths[name] = wav_file
                break

    def play(self, name: str) -> None:
        if self._pygame_sounds is None:
            self._init_backend()
        if self._pygame_sounds:
            snd = self._pygame_sounds.get(name)
            if snd is not None:
                try:
                    snd.play()  # type: ignore[attr-defined]
                except Exception:
                    pass
        elif self._cli_player and name in self._wav_paths:
            self._procs = [p for p in self._procs if p.poll() is None]
            if len(self._procs) < 4:
                try:
                    self._procs.append(
                        subprocess.Popen(
                            [self._cli_player, self._wav_paths[name]],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                        )
                    )
                except OSError:
                    pass


sfx = SoundBank(
    {
        "a": make_wav(440, 880, duration=0.095, volume=0.32),     # Rising A4 -> A5
        "b": make_wav(587, 1175, duration=0.095, volume=0.32),    # Rising D5 -> D6
        "x": make_wav(988, 494, duration=0.095, volume=0.32),     # Falling B5 -> B4
        "y": make_wav(1319, 659, duration=0.095, volume=0.32),    # Falling E6 -> E5
        "edge": make_wav(240, 110, duration=0.035, volume=0.14),  # Soft arrival pop
    }
)

uhm = UnicornHATMini()
uhm.set_brightness(0.2)
width, height = uhm.get_shape()

button_a = Button(5)   # Top-left
button_b = Button(6)   # Bottom-left
button_x = Button(16)  # Top-right
button_y = Button(24)  # Bottom-right

# Active pixels: each item is [x, y, dx, (r, g, b)]
pixels = []


def spawn_left(color, sound_name):
    pixels.append([0, random.randrange(height), 1, color])
    sfx.play(sound_name)


def spawn_right(color, sound_name):
    pixels.append([width - 1, random.randrange(height), -1, color])
    sfx.play(sound_name)


button_a.when_pressed = lambda: spawn_left((255, 60, 80), "a")     # Red
button_b.when_pressed = lambda: spawn_left((0, 210, 255), "b")     # Cyan
button_x.when_pressed = lambda: spawn_right((255, 200, 0), "x")    # Gold
button_y.when_pressed = lambda: spawn_right((50, 255, 100), "y")   # Green

uhm.clear()
uhm.show()
print("Press A/B (left) or X/Y (right) to launch pixels! Ctrl+C / Esc to exit.")

try:
    while True:
        uhm.clear()
        next_pixels = []
        hit_edge = False
        for x, y, dx, (r, g, b) in pixels:
            if 0 <= x < width:
                uhm.set_pixel(x, y, r, g, b)
                next_pixels.append([x + dx, y, dx, (r, g, b)])
            else:
                hit_edge = True
        pixels = next_pixels
        if hit_edge:
            sfx.play("edge")

        uhm.show()
        time.sleep(0.05)
except KeyboardInterrupt:
    uhm.clear()
    uhm.show()
