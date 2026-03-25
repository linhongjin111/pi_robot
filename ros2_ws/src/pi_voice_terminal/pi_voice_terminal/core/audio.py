from __future__ import annotations

import math
import struct
import wave
from collections import deque
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class TrimmedAudio:
    output_path: str
    voiced: bool
    original_duration_ms: int
    trimmed_duration_ms: int
    sample_rate_hz: int
    channels: int


@dataclass(frozen=True)
class VoiceWindow:
    pcm_bytes: bytes
    rms: float
    duration_ms: int


def alsa_sample_width_bytes(sample_format: str) -> int:
    widths = {
        "S16_LE": 2,
        "S32_LE": 4,
    }
    try:
        return widths[sample_format]
    except KeyError as exc:
        raise ValueError(f"Unsupported ALSA sample format: {sample_format}") from exc


def build_arecord_command(
    *,
    device: str,
    sample_rate_hz: int,
    channels: int,
    duration_s: int,
    output_path: str,
    sample_format: str = "S16_LE",
) -> list[str]:
    return [
        "arecord",
        "-q",
        "-D",
        device,
        "-f",
        sample_format,
        "-r",
        str(sample_rate_hz),
        "-c",
        str(channels),
        "-d",
        str(duration_s),
        output_path,
    ]


def build_arecord_raw_capture_command(
    *,
    device: str,
    sample_rate_hz: int,
    channels: int,
    duration_s: int,
    sample_format: str = "S16_LE",
) -> list[str]:
    return [
        "arecord",
        "-q",
        "-D",
        device,
        "-f",
        sample_format,
        "-r",
        str(sample_rate_hz),
        "-c",
        str(channels),
        "-d",
        str(duration_s),
        "-t",
        "raw",
    ]


def build_arecord_stream_command(
    *,
    device: str,
    sample_rate_hz: int,
    channels: int,
    sample_format: str = "S16_LE",
) -> list[str]:
    return [
        "arecord",
        "-q",
        "-D",
        device,
        "-f",
        sample_format,
        "-r",
        str(sample_rate_hz),
        "-c",
        str(channels),
        "-t",
        "raw",
    ]


def convert_pcm_to_s16_mono(
    pcm_bytes: bytes,
    *,
    input_sample_format: str,
    input_channels: int,
    input_sample_rate_hz: int,
    output_sample_rate_hz: int,
    channel_select: str = "left",
) -> bytes:
    if input_channels < 1:
        raise ValueError("input_channels must be >= 1")
    if output_sample_rate_hz <= 0 or input_sample_rate_hz <= 0:
        raise ValueError("sample rates must be positive")
    if not pcm_bytes:
        return b""

    channel_index = 0 if channel_select == "left" else min(1, input_channels - 1)
    sample_width = alsa_sample_width_bytes(input_sample_format)
    frame_width = input_channels * sample_width
    remainder = len(pcm_bytes) % frame_width
    if remainder:
        pcm_bytes = pcm_bytes[: len(pcm_bytes) - remainder]
        if not pcm_bytes:
            return b""

    if input_sample_format == "S16_LE":
        frame_values = struct.unpack(f"<{len(pcm_bytes) // 2}h", pcm_bytes)
        selected = frame_values[channel_index::input_channels]
    elif input_sample_format == "S32_LE":
        frame_values = struct.unpack(f"<{len(pcm_bytes) // 4}i", pcm_bytes)
        selected = [max(-32768, min(32767, value >> 16)) for value in frame_values[channel_index::input_channels]]
    else:
        raise ValueError(f"Unsupported input sample format: {input_sample_format}")

    if output_sample_rate_hz == input_sample_rate_hz:
        return struct.pack(f"<{len(selected)}h", *selected)

    ratio = input_sample_rate_hz / output_sample_rate_hz
    converted: list[int] = []
    position = 0.0
    length = len(selected)
    while int(position) < length:
        converted.append(selected[int(position)])
        position += ratio

    return struct.pack(f"<{len(converted)}h", *converted)


def iter_voice_windows(
    pcm_stream: bytes,
    *,
    sample_rate_hz: int,
    channels: int,
    frame_ms: int,
) -> list[VoiceWindow]:
    sample_width_bytes = 2
    bytes_per_frame = channels * sample_width_bytes
    samples_per_window = max(1, int(sample_rate_hz * frame_ms / 1000))
    window_bytes = samples_per_window * bytes_per_frame
    windows: list[VoiceWindow] = []

    for offset in range(0, len(pcm_stream), window_bytes):
        chunk = pcm_stream[offset : offset + window_bytes]
        if len(chunk) < window_bytes:
            break
        windows.append(
            VoiceWindow(
                pcm_bytes=chunk,
                rms=pcm_rms(chunk),
                duration_ms=_duration_ms(len(chunk) // bytes_per_frame, sample_rate_hz),
            )
        )
    return windows


def collect_voiced_segments(
    windows: list[VoiceWindow],
    *,
    rms_threshold: int,
    preroll_windows: int,
    trailing_silence_windows: int,
    min_voiced_windows: int = 2,
    max_segment_windows: int | None = None,
) -> list[bytes]:
    segments: list[bytes] = []
    prebuffer: deque[bytes] = deque(maxlen=max(0, preroll_windows))
    current: list[bytes] = []
    voiced_windows = 0
    trailing_silence = 0

    for window in windows:
        is_voiced = window.rms >= rms_threshold

        if current:
            current.append(window.pcm_bytes)
            if is_voiced:
                voiced_windows += 1
                trailing_silence = 0
            else:
                trailing_silence += 1

            if max_segment_windows and len(current) >= max_segment_windows:
                if voiced_windows >= min_voiced_windows:
                    segments.append(b"".join(current))
                current = []
                voiced_windows = 0
                trailing_silence = 0
                prebuffer.clear()
                continue

            if trailing_silence > trailing_silence_windows:
                if voiced_windows >= min_voiced_windows:
                    keep_count = max(0, len(current) - (trailing_silence - trailing_silence_windows))
                    segments.append(b"".join(current[:keep_count]))
                current = []
                voiced_windows = 0
                trailing_silence = 0
                prebuffer.clear()
                continue
        else:
            prebuffer.append(window.pcm_bytes)
            if is_voiced:
                current = list(prebuffer)
                voiced_windows = 1
                trailing_silence = 0

    if current and voiced_windows >= min_voiced_windows:
        segments.append(b"".join(current))

    return segments


def write_pcm_wav(
    output_path: str,
    pcm_bytes: bytes,
    *,
    sample_rate_hz: int,
    channels: int,
    sample_width_bytes: int = 2,
) -> None:
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(target), "wb") as writer:
        writer.setnchannels(channels)
        writer.setsampwidth(sample_width_bytes)
        writer.setframerate(sample_rate_hz)
        writer.writeframes(pcm_bytes)


def trim_wav_file(
    input_path: str,
    output_path: str,
    *,
    frame_ms: int = 32,
    rms_threshold: int = 450,
    preroll_ms: int = 160,
    postroll_ms: int = 240,
) -> TrimmedAudio:
    source = Path(input_path)
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)

    with wave.open(str(source), "rb") as reader:
        channels = reader.getnchannels()
        sample_width_bytes = reader.getsampwidth()
        sample_rate_hz = reader.getframerate()
        frame_count = reader.getnframes()
        pcm_bytes = reader.readframes(frame_count)

    if sample_width_bytes != 2:
        raise ValueError(
            "Only 16-bit PCM WAV files are supported for local VAD trimming"
        )

    bytes_per_frame = channels * sample_width_bytes
    samples_per_window = max(1, int(sample_rate_hz * frame_ms / 1000))
    window_bytes = samples_per_window * bytes_per_frame

    active_windows: list[int] = []
    for window_index, offset in enumerate(range(0, len(pcm_bytes), window_bytes)):
        chunk = pcm_bytes[offset : offset + window_bytes]
        if pcm_rms(chunk) >= rms_threshold:
            active_windows.append(window_index)

    if active_windows:
        preroll_windows = math.ceil(preroll_ms / frame_ms)
        postroll_windows = math.ceil(postroll_ms / frame_ms)
        start_window = max(0, active_windows[0] - preroll_windows)
        end_window = active_windows[-1] + postroll_windows + 1
        start_byte = start_window * window_bytes
        end_byte = min(len(pcm_bytes), end_window * window_bytes)
        trimmed_bytes = pcm_bytes[start_byte:end_byte]
        voiced = True
    else:
        trimmed_bytes = pcm_bytes
        voiced = False

    with wave.open(str(target), "wb") as writer:
        writer.setnchannels(channels)
        writer.setsampwidth(sample_width_bytes)
        writer.setframerate(sample_rate_hz)
        writer.writeframes(trimmed_bytes)

    return TrimmedAudio(
        output_path=str(target),
        voiced=voiced,
        original_duration_ms=_duration_ms(frame_count, sample_rate_hz),
        trimmed_duration_ms=_duration_ms(len(trimmed_bytes) // bytes_per_frame, sample_rate_hz),
        sample_rate_hz=sample_rate_hz,
        channels=channels,
    )


def _duration_ms(frame_count: int, sample_rate_hz: int) -> int:
    if sample_rate_hz <= 0:
        return 0
    return int(frame_count * 1000 / sample_rate_hz)


def pcm_rms(chunk: bytes) -> float:
    if not chunk:
        return 0.0

    total = 0
    count = 0
    for (sample,) in struct.iter_unpack("<h", chunk[: len(chunk) - (len(chunk) % 2)]):
        total += sample * sample
        count += 1

    if count == 0:
        return 0.0

    return math.sqrt(total / count)
