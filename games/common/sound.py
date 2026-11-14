"""Reusable retro SFX synthesizer & Bluetooth-optimized SoundBank.

Designed for both the desktop Pygame simulator (macOS/Windows/Linux) and
headless Raspberry Pi hardware (especially Pi Zero 2 W + Bluetooth A2DP
speakers over PipeWire/PulseAudio/ALSA) with zero extra Pi dependencies.

Why a persistent PCM stream on Linux/Pi?
  Spawning one-shot `pw-play` / `aplay` processes for 35-95 ms arcade chirps
  lets WirePlumber and Bluetooth speaker amplifiers enter standby between
  button presses; waking an A2DP transport takes 100-300 ms, clipping or
  swallowing short SFX. `SoundBank` instead keeps a single 48 kHz stereo stream
  open (with an optional -90 dBFS +/-1 LSB keep-alive dither) and mixes voices
  in ~10.7 ms chunks with a 4 KB kernel pipe cap (~21 ms).
"""

from __future__ import annotations

import array
import atexit
import io
import math
import os
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import wave
import weakref
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None  # type: ignore[assignment]

Waveform = Literal["synth", "sine", "square", "triangle", "noise"]

SAMPLE_RATE = 48000
CHUNK_FRAMES = 512  # 512 frames @ 48 kHz = ~10.67 ms per mixer slice
CHUNK_BYTES = CHUNK_FRAMES * 2 * 2  # 16-bit stereo = 2048 bytes
_F_SETPIPE_SZ = getattr(fcntl, "F_SETPIPE_SZ", 1031) if fcntl is not None else 1031


def _oscillator(waveform: Waveform, phase: float, rng: random.Random) -> float:
    if waveform == "synth":
        return 0.72 * math.sin(phase) + 0.28 * math.sin(3.0 * phase)
    if waveform == "sine":
        return math.sin(phase)
    if waveform == "square":
        return 1.0 if math.sin(phase) >= 0.0 else -1.0
    if waveform == "triangle":
        norm = (phase / (2.0 * math.pi)) % 1.0
        return 4.0 * abs(norm - 0.5) - 1.0
    if waveform == "noise":
        return rng.uniform(-1.0, 1.0)
    raise ValueError(f"Unsupported waveform: {waveform!r}")


def _synth_pcm_mono(
    f_start: float,
    f_end: float,
    duration: float,
    volume: float,
    waveform: Waveform,
    sample_rate: int,
    rng: random.Random,
) -> array.array[int]:
    n_samples = max(1, int(round(sample_rate * max(0.0, duration))))
    if volume <= 0.0 or (f_start <= 0.0 and f_end <= 0.0 and waveform != "noise"):
        return array.array("h", [0] * n_samples)

    samples = array.array("h", [0] * n_samples)
    phase = 0.0
    attack = max(1, int(sample_rate * 0.004))
    two_pi_over_sr = 2.0 * math.pi / sample_rate
    denom = max(1, n_samples - 1)
    clamped_vol = max(0.0, min(1.0, volume))

    for i in range(n_samples):
        t = i / denom
        freq = f_start + (f_end - f_start) * t
        env = min(1.0, i / attack) * ((1.0 - t) ** 1.5)
        phase += two_pi_over_sr * max(0.0, freq)
        raw = _oscillator(waveform, phase, rng)
        val = int(max(-1.0, min(1.0, raw * env * clamped_vol)) * 32767)
        samples[i] = val

    return samples


def _encode_wav_mono(samples: array.array[int], sample_rate: int) -> bytes:
    pcm = array.array("h", samples)
    if sys.byteorder != "little":
        pcm.byteswap()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())
    return buf.getvalue()


def make_wav(
    f_start: float,
    f_end: float,
    duration: float = 0.09,
    volume: float = 0.32,
    *,
    waveform: Waveform = "synth",
    sample_rate: int = SAMPLE_RATE,
    seed: int = 0,
) -> bytes:
    """Synthesize a 16-bit mono retro arcade chirp as in-memory WAV bytes."""
    rng = random.Random(seed)
    samples = _synth_pcm_mono(
        f_start=f_start,
        f_end=f_end,
        duration=duration,
        volume=volume,
        waveform=waveform,
        sample_rate=sample_rate,
        rng=rng,
    )
    return _encode_wav_mono(samples, sample_rate)


def make_sequence(
    notes: Sequence[tuple[float, float] | tuple[float, float, float]],
    *,
    volume: float = 0.30,
    waveform: Waveform = "synth",
    gap: float = 0.008,
    sample_rate: int = SAMPLE_RATE,
    seed: int = 0,
) -> bytes:
    """Synthesize a multi-note retro jingle as in-memory WAV bytes.

    Each item in `notes` is either `(freq_hz, duration_sec)` for a steady note
    (use `freq_hz=0` for a silent rest) or `(f_start_hz, f_end_hz, duration_sec)`
    for a pitch-swept note.
    """
    rng = random.Random(seed)
    combined = array.array("h")
    gap_samples = array.array("h", [0] * max(0, int(round(sample_rate * gap))))

    for idx, spec in enumerate(notes):
        if len(spec) == 2:
            f0, dur = spec
            f1 = f0
        elif len(spec) == 3:
            f0, f1, dur = spec
        else:
            raise ValueError(f"Expected 2- or 3-tuple note spec, got {spec!r}")

        combined.extend(
            _synth_pcm_mono(
                f_start=f0,
                f_end=f1,
                duration=dur,
                volume=volume,
                waveform=waveform,
                sample_rate=sample_rate,
                rng=rng,
            )
        )
        if gap_samples and idx < len(notes) - 1:
            combined.extend(gap_samples)

    if not combined:
        combined.append(0)
    return _encode_wav_mono(combined, sample_rate)


def _decode_wav_mono(wav_bytes: bytes, target_rate: int) -> array.array[int]:
    """Decode uncompressed WAV bytes to signed 16-bit mono samples at `target_rate`."""
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        n_channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        src_rate = wf.getframerate()
        raw = wf.readframes(wf.getnframes())

    if not raw or n_channels < 1 or src_rate <= 0:
        return array.array("h", [0])

    if sampwidth == 2:
        unpacked = array.array("h")
        unpacked.frombytes(raw)
        if sys.byteorder != "little":
            unpacked.byteswap()
        if n_channels == 1:
            mono = unpacked
        else:
            n_frames = len(unpacked) // n_channels
            mono = array.array(
                "h",
                (
                    sum(unpacked[i * n_channels : (i + 1) * n_channels]) // n_channels
                    for i in range(n_frames)
                ),
            )
    elif sampwidth == 1:
        # 8-bit WAV PCM is unsigned (0..255, midpoint 128)
        n_frames = len(raw) // n_channels
        mono = array.array(
            "h",
            (
                ((sum(raw[i * n_channels : (i + 1) * n_channels]) // n_channels) - 128) << 8
                for i in range(n_frames)
            ),
        )
    elif sampwidth in (3, 4):
        frame_stride = sampwidth * n_channels
        n_frames = len(raw) // frame_stride
        mono = array.array("h", [0] * n_frames)
        for i in range(n_frames):
            acc = 0
            base = i * frame_stride
            for ch in range(n_channels):
                # Most-significant 16 bits of little-endian 24/32-bit PCM
                hi_offset = base + ch * sampwidth + (sampwidth - 2)
                acc += struct.unpack_from("<h", raw, hi_offset)[0]
            mono[i] = acc // n_channels
    else:
        raise ValueError(f"Unsupported WAV sample width: {sampwidth} bytes")

    if not mono:
        return array.array("h", [0])
    if src_rate == target_rate:
        return mono

    out_len = max(1, int(round(len(mono) * target_rate / src_rate)))
    if out_len == 1 or len(mono) == 1:
        return array.array("h", [mono[0]] * out_len)

    resampled = array.array("h", [0] * out_len)
    scale = (len(mono) - 1) / (out_len - 1)
    last_idx = len(mono) - 1
    for i in range(out_len):
        pos = i * scale
        idx = int(pos)
        if idx >= last_idx:
            resampled[i] = mono[last_idx]
        else:
            frac = pos - idx
            resampled[i] = int(round(mono[idx] * (1.0 - frac) + mono[idx + 1] * frac))
    return resampled


def _mono_to_stereo_le_bytes(mono: array.array[int]) -> bytes:
    stereo = array.array("h", [0] * (len(mono) * 2))
    stereo[0::2] = mono
    stereo[1::2] = mono
    if sys.byteorder != "little":
        stereo.byteswap()
    return stereo.tobytes()


def _build_idle_chunk(frames: int, keepalive: bool) -> bytes:
    if not keepalive:
        return b"\x00" * (frames * 4)
    # Alternating +/-1 LSB (-90 dBFS): completely inaudible, prevents Bluetooth
    # Class-D speaker amps from muting on all-zero digital silence.
    mono = array.array("h", (1 if (i & 1) == 0 else -1 for i in range(frames)))
    return _mono_to_stereo_le_bytes(mono)


@dataclass(frozen=True)
class _PreparedClip:
    wav_bytes: bytes
    mono: array.array[int]
    stereo_bytes: bytes


@dataclass
class _ActiveVoice:
    clip: _PreparedClip
    pos: int = 0  # Frame offset into clip.mono
    volume: float = 1.0


class SoundBank:
    """Cross-platform low-latency SFX player optimized for Bluetooth & desktop sim.

    Backend priority:
      - Headless (`UNICORN_SIM_HEADLESS=1`): silent no-op for fast unit tests.
      - Linux (Raspberry Pi): persistent 48 kHz stereo PCM pipe (`pw-play --raw`,
        `pacat`, or `aplay`) that keeps Bluetooth A2DP awake without spawning
        subprocesses per button press; falls back to `pygame.mixer` or one-shot CLI.
      - macOS / Windows: `pygame.mixer` first (shares process cleanly with the
        desktop simulator), falling back to streaming or one-shot CLI (`afplay`).
    """

    def __init__(
        self,
        clips: Mapping[str, bytes | str | os.PathLike[str]] | None = None,
        *,
        sample_rate: int = SAMPLE_RATE,
        keepalive: bool = True,
        max_voices: int = 8,
        eager: bool = True,
    ) -> None:
        self._rate = sample_rate
        self._keepalive = keepalive
        self._max_voices = max(1, max_voices)
        self._idle_chunk = _build_idle_chunk(CHUNK_FRAMES, keepalive=keepalive)

        self._lock = threading.Lock()
        self._clips: dict[str, _PreparedClip] = {}
        self._voices: list[_ActiveVoice] = []

        self._backend: str = "uninitialized"
        self._pygame_sounds: dict[str, object] = {}

        self._stream_cmd: list[str] | None = None
        self._stream_proc: subprocess.Popen[bytes] | None = None
        self._stream_thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._pace_writes = True

        self._cli_player: str | None = None
        self._temp_dir: tempfile.TemporaryDirectory[str] | None = None
        self._wav_paths: dict[str, str] = {}
        self._oneshot_procs: list[subprocess.Popen[bytes]] = []

        if clips:
            for name, source in clips.items():
                self.register(name, source)

        weak_self = weakref.ref(self)
        atexit.register(lambda: (s := weak_self()) is not None and s.close())

        if eager:
            self._ensure_initialized()

    @property
    def backend(self) -> str:
        """Active audio backend identifier."""
        self._ensure_initialized()
        return self._backend

    def register(self, name: str, source: bytes | str | os.PathLike[str]) -> None:
        """Register or replace a named WAV clip from raw WAV bytes or a file path."""
        wav_bytes = source if isinstance(source, bytes) else Path(source).read_bytes()
        mono = _decode_wav_mono(wav_bytes, target_rate=self._rate)
        prepared = _PreparedClip(
            wav_bytes=wav_bytes,
            mono=mono,
            stereo_bytes=_mono_to_stereo_le_bytes(mono),
        )
        with self._lock:
            self._clips[name] = prepared
            if self._backend == "pygame":
                self._load_pygame_clip(name, wav_bytes)
            elif self._backend == "cli-oneshot" and self._temp_dir is not None:
                self._write_oneshot_wav(name, wav_bytes)

    def play(self, name: str, *, volume: float = 1.0) -> None:
        """Trigger `name` non-blockingly (safe to call from GPIO callback threads)."""
        if volume <= 0.0:
            return
        self._ensure_initialized()
        clamped_vol = min(1.0, float(volume))

        with self._lock:
            clip = self._clips.get(name)
            if clip is None or self._backend in ("headless", "none"):
                return

            if self._backend == "pygame":
                snd = self._pygame_sounds.get(name)
                if snd is not None:
                    try:
                        snd.set_volume(clamped_vol)  # type: ignore[attr-defined]
                        snd.play()  # type: ignore[attr-defined]
                    except Exception:
                        pass
                return

            if self._backend.endswith("-stream"):
                if self._stream_proc is None or self._stream_proc.poll() is not None:
                    self._respawn_stream_locked()
                if len(self._voices) >= self._max_voices:
                    self._voices.pop(0)
                self._voices.append(_ActiveVoice(clip=clip, pos=0, volume=clamped_vol))
                return

            if self._backend == "cli-oneshot" and self._cli_player and name in self._wav_paths:
                self._oneshot_procs = [p for p in self._oneshot_procs if p.poll() is None]
                if len(self._oneshot_procs) < min(4, self._max_voices):
                    try:
                        self._oneshot_procs.append(
                            subprocess.Popen(
                                [self._cli_player, self._wav_paths[name]],
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL,
                            )
                        )
                    except OSError:
                        pass

    def stop_all(self) -> None:
        """Stop all currently playing voices."""
        with self._lock:
            self._voices.clear()
            if self._backend == "pygame":
                try:
                    import pygame

                    if pygame.mixer.get_init():
                        pygame.mixer.stop()
                except Exception:
                    pass

    def close(self) -> None:
        """Cleanly shut down background audio stream and temporary resources."""
        self._stop_event.set()
        with self._lock:
            self._voices.clear()
            proc = self._stream_proc
            self._stream_proc = None
            thread = self._stream_thread
            self._stream_thread = None
            temp_dir = self._temp_dir
            self._temp_dir = None

        if proc is not None:
            if proc.stdin is not None:
                try:
                    proc.stdin.close()
                except OSError:
                    pass
            try:
                proc.wait(timeout=0.2)
            except subprocess.TimeoutExpired:
                proc.terminate()
                try:
                    proc.wait(timeout=0.2)
                except subprocess.TimeoutExpired:
                    proc.kill()
            except OSError:
                pass

        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=0.2)

        if temp_dir is not None:
            try:
                temp_dir.cleanup()
            except OSError:
                pass

    def __enter__(self) -> SoundBank:
        self._ensure_initialized()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()

    # ------------------------------------------------------------------
    # Internal backend initialization & streaming mixer
    # ------------------------------------------------------------------

    def _ensure_initialized(self) -> None:
        if self._backend != "uninitialized":
            return
        with self._lock:
            if self._backend != "uninitialized":
                return
            self._stop_event.clear()

            if os.environ.get("UNICORN_SIM_HEADLESS") == "1":
                self._backend = "headless"
                return

            # If the Pygame desktop simulator is already active in this process,
            # prefer pygame.mixer even on Linux desktops; otherwise on Linux
            # (Raspberry Pi hardware) prefer the direct PipeWire/ALSA stream.
            pygame_already_loaded = "pygame" in sys.modules
            prefer_stream_first = sys.platform.startswith("linux") and not pygame_already_loaded

            initializers = (
                (self._try_init_stream, self._try_init_pygame, self._try_init_oneshot)
                if prefer_stream_first
                else (self._try_init_pygame, self._try_init_stream, self._try_init_oneshot)
            )
            for init_fn in initializers:
                if init_fn():
                    return

            self._backend = "none"

    def _try_init_pygame(self) -> bool:
        try:
            os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
            import pygame

            if not pygame.mixer.get_init():
                pygame.mixer.pre_init(frequency=self._rate, size=-16, channels=2, buffer=512)
                pygame.mixer.init()
            pygame.mixer.set_num_channels(max(8, self._max_voices))
            self._pygame_sounds = {}
            for name, clip in self._clips.items():
                self._load_pygame_clip(name, clip.wav_bytes)
            self._backend = "pygame"
            return True
        except Exception:
            self._pygame_sounds = {}
            return False

    def _load_pygame_clip(self, name: str, wav_bytes: bytes) -> None:
        try:
            import pygame

            self._pygame_sounds[name] = pygame.mixer.Sound(io.BytesIO(wav_bytes))
        except Exception:
            pass

    def _stream_candidates(self) -> list[tuple[str, list[str]]]:
        r = str(self._rate)
        candidates: list[tuple[str, list[str]]] = []
        pw_play = shutil.which("pw-play") or shutil.which("pw-cat")
        if pw_play:
            cmd = [pw_play]
            if os.path.basename(pw_play) == "pw-cat":
                cmd.append("--playback")
            cmd.extend(["--raw", f"--rate={r}", "--format=s16", "--channels=2", "--latency=25ms", "-"])
            candidates.append(("pipewire-stream", cmd))

        pacat = shutil.which("pacat")
        if pacat:
            candidates.append(
                (
                    "pulse-stream",
                    [pacat, "--playback", "--raw", f"--rate={r}", "--format=s16le", "--channels=2", "--latency-msec=25"],
                )
            )

        aplay = shutil.which("aplay")
        if aplay:
            candidates.append(
                (
                    "alsa-stream",
                    [aplay, "-q", "-t", "raw", "-f", "S16_LE", "-r", r, "-c", "2", "--buffer-size=1024", "-"],
                )
            )
        return candidates

    def _spawn_stream_process(self, cmd: list[str]) -> tuple[subprocess.Popen[bytes] | None, bool]:
        try:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                bufsize=0,
            )
        except OSError:
            return None, True

        assert proc.stdin is not None
        pace_writes = True
        if fcntl is not None:
            try:
                # Shrink Linux kernel pipe buffer to 4096 bytes (~21.3 ms @ 48 kHz stereo)
                # so blocking writes naturally lock onto the Bluetooth/audio clock without
                # queuing seconds of silence ahead.
                actual_sz = fcntl.fcntl(proc.stdin.fileno(), _F_SETPIPE_SZ, 4096)
                if isinstance(actual_sz, int) and 0 < actual_sz <= 8192:
                    pace_writes = False
            except OSError:
                pace_writes = True

        try:
            os.write(proc.stdin.fileno(), self._idle_chunk)
            time.sleep(0.015)
            if proc.poll() is not None:
                proc.stdin.close()
                return None, True
        except OSError:
            try:
                proc.stdin.close()
            except OSError:
                pass
            proc.terminate()
            return None, True

        return proc, pace_writes

    def _try_init_stream(self) -> bool:
        for backend_name, cmd in self._stream_candidates():
            proc, pace_writes = self._spawn_stream_process(cmd)
            if proc is not None:
                self._backend = backend_name
                self._stream_cmd = cmd
                self._stream_proc = proc
                self._pace_writes = pace_writes
                self._start_mixer_thread_locked()
                return True
        return False

    def _respawn_stream_locked(self) -> None:
        if self._stop_event.is_set() or not self._stream_cmd:
            return
        proc, pace_writes = self._spawn_stream_process(self._stream_cmd)
        if proc is not None:
            self._stream_proc = proc
            self._pace_writes = pace_writes
            if self._stream_thread is None or not self._stream_thread.is_alive():
                self._start_mixer_thread_locked()

    def _start_mixer_thread_locked(self) -> None:
        thread = threading.Thread(
            target=self._mixer_loop,
            name="uhm-soundbank-mixer",
            daemon=True,
        )
        self._stream_thread = thread
        thread.start()

    def _mix_chunk(self, frames: int = CHUNK_FRAMES) -> bytes:
        """Mix up to `frames` stereo frames from active voices (thread-safe)."""
        with self._lock:
            if not self._voices:
                return self._idle_chunk if frames == CHUNK_FRAMES else _build_idle_chunk(frames, self._keepalive)

            # Fast path: single voice at unity gain -> slice pre-interleaved stereo bytes
            if len(self._voices) == 1 and self._voices[0].volume >= 0.999:
                v = self._voices[0]
                total_frames = len(v.clip.mono)
                avail = total_frames - v.pos
                if avail >= frames:
                    start_b = v.pos * 4
                    v.pos += frames
                    if v.pos >= total_frames:
                        self._voices.clear()
                    return v.clip.stereo_bytes[start_b : start_b + frames * 4]

            acc = [0] * frames
            still_active: list[_ActiveVoice] = []
            for v in self._voices:
                mono = v.clip.mono
                avail = min(frames, len(mono) - v.pos)
                if avail <= 0:
                    continue
                vol = v.volume
                base = v.pos
                if vol >= 0.999:
                    for i in range(avail):
                        acc[i] += mono[base + i]
                else:
                    for i in range(avail):
                        acc[i] += int(mono[base + i] * vol)
                v.pos += avail
                if v.pos < len(mono):
                    still_active.append(v)
            self._voices = still_active

        # Add +/-1 LSB keepalive on any silent tail samples if enabled
        if self._keepalive:
            for i in range(frames):
                if acc[i] == 0:
                    acc[i] = 1 if (i & 1) == 0 else -1

        mono_out = array.array(
            "h",
            (32767 if s > 32767 else (-32768 if s < -32768 else s) for s in acc),
        )
        return _mono_to_stereo_le_bytes(mono_out)

    def _mixer_loop(self) -> None:
        chunk_dt = CHUNK_FRAMES / self._rate
        next_deadline = time.monotonic()

        while not self._stop_event.is_set():
            with self._lock:
                proc = self._stream_proc
                pace = self._pace_writes

            if proc is None or proc.stdin is None or proc.poll() is not None:
                break

            if pace:
                now = time.monotonic()
                sleep_s = next_deadline - now
                if sleep_s > 0.001:
                    if self._stop_event.wait(timeout=sleep_s):
                        break
                elif now - next_deadline > chunk_dt * 3:
                    next_deadline = now
                next_deadline += chunk_dt

            chunk = self._mix_chunk(CHUNK_FRAMES)
            try:
                fd = proc.stdin.fileno()
                view = memoryview(chunk)
                while view and not self._stop_event.is_set():
                    written = os.write(fd, view)
                    view = view[written:]
            except (BrokenPipeError, OSError, ValueError):
                break

    def _try_init_oneshot(self) -> bool:
        for candidate in ("afplay", "pw-play", "paplay", "aplay"):
            path = shutil.which(candidate)
            if path:
                self._cli_player = path
                self._temp_dir = tempfile.TemporaryDirectory(prefix="uhm_sfx_")
                for name, clip in self._clips.items():
                    self._write_oneshot_wav(name, clip.wav_bytes)
                self._backend = "cli-oneshot"
                return True
        return False

    def _write_oneshot_wav(self, name: str, wav_bytes: bytes) -> None:
        if self._temp_dir is None:
            return
        wav_path = os.path.join(self._temp_dir.name, f"{name}.wav")
        with open(wav_path, "wb") as f:
            f.write(wav_bytes)
        self._wav_paths[name] = wav_path
