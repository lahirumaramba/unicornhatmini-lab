"""Unit tests for reusable retro SFX synthesizer & Bluetooth SoundBank."""

from __future__ import annotations

import array
import io
import os
import sys
import time
import wave

import pytest

from games.common import SAMPLE_RATE, SoundBank, make_sequence, make_wav
from games.common.sound import CHUNK_BYTES, CHUNK_FRAMES, _decode_wav_mono


@pytest.mark.parametrize("waveform", ["synth", "sine", "square", "triangle", "noise"])
def test_make_wav_waveforms_produce_valid_16bit_wav(waveform: str) -> None:
    wav_bytes = make_wav(440, 880, duration=0.05, volume=0.4, waveform=waveform)  # type: ignore[arg-type]
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getsampwidth() == 2
        assert wf.getframerate() == SAMPLE_RATE
        assert wf.getnframes() == int(round(SAMPLE_RATE * 0.05))
        samples = array.array("h")
        samples.frombytes(wf.readframes(wf.getnframes()))
    assert any(s != 0 for s in samples)


def test_make_sequence_combines_notes_sweeps_and_rests() -> None:
    wav_bytes = make_sequence(
        [
            (523.25, 0.04),          # Steady C5
            (0.0, 0.02),             # Rest
            (659.25, 783.99, 0.05),  # Sweep E5 -> G5
        ],
        gap=0.005,
        waveform="square",
    )
    decoded = _decode_wav_mono(wav_bytes, target_rate=SAMPLE_RATE)
    expected_min = int(SAMPLE_RATE * (0.04 + 0.02 + 0.05))
    assert len(decoded) > expected_min


def test_decode_wav_resamples_and_handles_8bit_and_stereo(tmp_path) -> None:
    # 22050 Hz mono -> resampled to 48000 Hz (~2.177x frames)
    lo_rate = make_wav(440, 440, duration=0.1, sample_rate=22050)
    resampled = _decode_wav_mono(lo_rate, target_rate=48000)
    assert abs(len(resampled) - 4800) <= 2

    # 8-bit stereo WAV file registered by Path
    stereo_8bit_path = tmp_path / "beep8.wav"
    with wave.open(str(stereo_8bit_path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(1)
        wf.setframerate(48000)
        wf.writeframes(bytes([200, 200, 60, 60] * 64))

    os.environ["UNICORN_SIM_HEADLESS"] = "1"
    with SoundBank({"beep8": stereo_8bit_path}) as bank:
        assert bank.backend == "headless"
        assert "beep8" in bank._clips
        assert any(s > 0 for s in bank._clips["beep8"].mono)


def test_keepalive_idle_and_polyphonic_mixing() -> None:
    os.environ["UNICORN_SIM_HEADLESS"] = "1"
    clip_loud = make_wav(600, 600, duration=0.05, volume=0.9, waveform="square")
    bank = SoundBank({"loud": clip_loud}, keepalive=True, max_voices=2, eager=False)
    bank._backend = "pipewire-stream"

    # Idle chunk has +/-1 LSB keepalive dither on both stereo channels
    idle = array.array("h")
    idle.frombytes(bank._mix_chunk(CHUNK_FRAMES))
    assert len(idle) == CHUNK_FRAMES * 2
    assert set(idle) == {-1, 1}

    # Silent idle when keepalive=False
    silent_bank = SoundBank(keepalive=False, eager=False)
    assert silent_bank._mix_chunk(CHUNK_FRAMES) == b"\x00" * CHUNK_BYTES

    # Single voice fast-path + polyphonic clamping without overflow
    bank._stream_cmd = []  # Avoid spawning real subprocess in unit mixer check
    bank._voices.clear()
    bank.play("loud", volume=1.0)
    one_voice = array.array("h")
    one_voice.frombytes(bank._mix_chunk(CHUNK_FRAMES))
    assert max(abs(x) for x in one_voice) > 10000

    # Triggering 3 voices with max_voices=2 evicts oldest cleanly and clamps sum
    bank.play("loud", volume=1.0)
    bank.play("loud", volume=1.0)
    bank.play("loud", volume=1.0)
    assert len(bank._voices) == 2
    two_voices = array.array("h")
    two_voices.frombytes(bank._mix_chunk(CHUNK_FRAMES))
    assert max(two_voices) <= 32767
    assert min(two_voices) >= -32768

    bank.stop_all()
    assert bank._voices == []
    bank.close()


def test_streaming_subprocess_end_to_end(monkeypatch, tmp_path) -> None:
    """Verify persistent raw-PCM subprocess streaming, mixing, and clean close."""
    monkeypatch.delenv("UNICORN_SIM_HEADLESS", raising=False)
    sink_file = tmp_path / "captured.raw"
    consumer_code = (
        "import pathlib, sys\n"
        f"out = pathlib.Path({str(sink_file)!r}).open('wb')\n"
        "while True:\n"
        "    chunk = sys.stdin.buffer.read(2048)\n"
        "    if not chunk:\n"
        "        break\n"
        "    out.write(chunk)\n"
        "    out.flush()\n"
    )

    bank = SoundBank({"chirp": make_wav(500, 1000, duration=0.04, volume=0.5)}, eager=False)
    monkeypatch.setattr(
        bank,
        "_stream_candidates",
        lambda: [("pipewire-stream", [sys.executable, "-u", "-c", consumer_code])],
    )
    # Force stream-first selection regardless of host OS (macOS vs Linux)
    monkeypatch.setattr(bank, "_try_init_pygame", lambda: False)

    assert bank.backend == "pipewire-stream"
    bank.play("chirp")
    time.sleep(0.08)
    bank.close()

    captured = sink_file.read_bytes()
    assert len(captured) >= CHUNK_BYTES
    samples = array.array("h")
    samples.frombytes(captured[: (len(captured) // 2) * 2])
    assert max(abs(s) for s in samples) > 2000
