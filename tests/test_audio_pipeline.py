import math
import struct
import wave
from pathlib import Path

from pi_voice_terminal.core.audio import (
    build_arecord_command,
    build_arecord_raw_capture_command,
    convert_pcm_to_s16_mono,
    trim_wav_file,
)


def test_build_arecord_command_uses_expected_alsa_parameters() -> None:
    command = build_arecord_command(
        device="hw:1,0",
        sample_rate_hz=16000,
        channels=1,
        duration_s=6,
        output_path="/tmp/capture.wav",
    )

    assert command == [
        "arecord",
        "-q",
        "-D",
        "hw:1,0",
        "-f",
        "S16_LE",
        "-r",
        "16000",
        "-c",
        "1",
        "-d",
        "6",
        "/tmp/capture.wav",
    ]


def test_build_arecord_raw_capture_command_uses_expected_parameters() -> None:
    command = build_arecord_raw_capture_command(
        device="hw:3,0",
        sample_rate_hz=48000,
        channels=2,
        duration_s=3,
        sample_format="S32_LE",
    )

    assert command == [
        "arecord",
        "-q",
        "-D",
        "hw:3,0",
        "-f",
        "S32_LE",
        "-r",
        "48000",
        "-c",
        "2",
        "-d",
        "3",
        "-t",
        "raw",
    ]


def test_convert_pcm_to_s16_mono_selects_left_channel_and_downsamples() -> None:
    left = [1000, 2000, 3000, 4000, 5000, 6000]
    right = [0] * len(left)
    interleaved: list[int] = []
    for lhs, rhs in zip(left, right, strict=True):
        interleaved.extend([lhs << 16, rhs << 16])

    pcm_bytes = struct.pack(f"<{len(interleaved)}i", *interleaved)
    converted = convert_pcm_to_s16_mono(
        pcm_bytes,
        input_sample_format="S32_LE",
        input_channels=2,
        input_sample_rate_hz=48000,
        output_sample_rate_hz=16000,
        channel_select="left",
    )

    samples = struct.unpack(f"<{len(converted) // 2}h", converted)
    assert list(samples) == [1000, 4000]


def test_convert_pcm_to_s16_mono_ignores_partial_frame_tail() -> None:
    interleaved = [1200 << 16, 0, 2400 << 16, 0]
    pcm_bytes = struct.pack(f"<{len(interleaved)}i", *interleaved) + b"\x01\x02"

    converted = convert_pcm_to_s16_mono(
        pcm_bytes,
        input_sample_format="S32_LE",
        input_channels=2,
        input_sample_rate_hz=48000,
        output_sample_rate_hz=48000,
        channel_select="left",
    )

    samples = struct.unpack(f"<{len(converted) // 2}h", converted)
    assert list(samples) == [1200, 2400]


def test_trim_wav_file_removes_leading_and_trailing_silence(tmp_path: Path) -> None:
    input_path = tmp_path / "input.wav"
    output_path = tmp_path / "output.wav"
    _write_test_wav(
        input_path,
        [
            _silence(0.30),
            _tone(0.35, amplitude=7000),
            _silence(0.30),
        ],
    )

    trimmed = trim_wav_file(
        str(input_path),
        str(output_path),
        frame_ms=32,
        rms_threshold=450,
        preroll_ms=0,
        postroll_ms=0,
    )

    assert trimmed.voiced is True
    assert trimmed.original_duration_ms > trimmed.trimmed_duration_ms
    assert 300 <= trimmed.trimmed_duration_ms <= 650
    assert output_path.exists()


def test_trim_wav_file_keeps_original_when_audio_is_silent(tmp_path: Path) -> None:
    input_path = tmp_path / "silent.wav"
    output_path = tmp_path / "silent-trimmed.wav"
    _write_test_wav(input_path, [_silence(0.60)])

    trimmed = trim_wav_file(str(input_path), str(output_path), frame_ms=32, rms_threshold=450)

    assert trimmed.voiced is False
    assert trimmed.original_duration_ms == trimmed.trimmed_duration_ms
    assert output_path.read_bytes() == input_path.read_bytes()


def _write_test_wav(path: Path, segments: list[list[int]], sample_rate_hz: int = 16000) -> None:
    samples = [sample for segment in segments for sample in segment]
    with wave.open(str(path), "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(sample_rate_hz)
        writer.writeframes(struct.pack(f"<{len(samples)}h", *samples))


def _silence(duration_s: float, sample_rate_hz: int = 16000) -> list[int]:
    return [0] * int(sample_rate_hz * duration_s)


def _tone(
    duration_s: float,
    *,
    amplitude: int,
    sample_rate_hz: int = 16000,
    frequency_hz: int = 440,
) -> list[int]:
    sample_count = int(sample_rate_hz * duration_s)
    return [
        int(amplitude * math.sin(2 * math.pi * frequency_hz * index / sample_rate_hz))
        for index in range(sample_count)
    ]
