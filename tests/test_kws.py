import math
import struct
import wave
from pathlib import Path

from pi_voice_terminal.core.clients import WhisperTranscription
from pi_voice_terminal.core.kws import TemplateWakeWordEngine, bootstrap_wake_word_templates


def test_template_kws_detects_similar_phrase(tmp_path: Path) -> None:
    template_dir = tmp_path / "templates"
    template_dir.mkdir()
    _write_wav(template_dir / "wake.wav", _wake_like_signal())

    engine = TemplateWakeWordEngine(
        template_dir=str(template_dir),
        threshold=0.58,
        frame_ms=20,
    )
    engine.reload()

    detection = engine.detect_pcm(_pcm_bytes(_wake_like_signal(speed=1.08, amplitude=0.82)))
    miss = engine.detect_pcm(_pcm_bytes(_other_signal()))

    assert engine.template_count == 1
    assert detection.detected is True
    assert detection.score >= 0.58
    assert miss.detected is False
    assert miss.score < detection.score


def test_bootstrap_wake_templates_keeps_only_wake_only_matches(tmp_path: Path) -> None:
    wake_log_dir = tmp_path / "wake_word"
    template_dir = tmp_path / "wake_templates"
    wake_log_dir.mkdir()

    _write_wav(wake_log_dir / "wake-only.wav", _wake_like_signal())
    _write_wav(wake_log_dir / "wake-inline.wav", _wake_like_signal(speed=1.04))
    _write_wav(wake_log_dir / "noise.wav", _other_signal())

    class FakeWhisper:
        def transcribe_file(self, file_path: str, *, language: str | None = None) -> WhisperTranscription:
            del language
            name = Path(file_path).name
            if name == "wake-only.wav":
                return WhisperTranscription(text="小派你好", language="zh")
            if name == "wake-inline.wav":
                return WhisperTranscription(text="小派你好，打开绿灯", language="zh")
            return WhisperTranscription(text="窗外有汽车声音", language="zh")

    copied = bootstrap_wake_word_templates(
        template_dir=str(template_dir),
        wake_log_dir=str(wake_log_dir),
        whisper=FakeWhisper(),  # type: ignore[arg-type]
        wake_phrase="小派你好",
        wake_aliases=(),
        max_templates=5,
        min_command_chars=1,
        max_edit_distance=1,
    )

    assert copied == 1
    assert sorted(path.name for path in template_dir.glob("*.wav")) == ["wake-only.wav"]


def _write_wav(path: Path, samples: list[int], sample_rate_hz: int = 16000) -> None:
    with wave.open(str(path), "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(sample_rate_hz)
        writer.writeframes(struct.pack(f"<{len(samples)}h", *samples))


def _pcm_bytes(samples: list[int]) -> bytes:
    return struct.pack(f"<{len(samples)}h", *samples)


def _wake_like_signal(*, speed: float = 1.0, amplitude: float = 1.0) -> list[int]:
    return _compose_signal(
        [
            (420, 0.18 / speed, 0.8),
            (620, 0.05 / speed, 0.0),
            (700, 0.22 / speed, 1.0),
            (520, 0.05 / speed, 0.0),
            (610, 0.24 / speed, 0.75),
        ],
        amplitude=amplitude,
    )


def _other_signal() -> list[int]:
    sample_rate_hz = 16000
    total = int(sample_rate_hz * 0.66)
    state = 17
    samples: list[int] = []
    for index in range(total):
        if 2200 <= index <= 3000 or 5600 <= index <= 6400:
            samples.append(0)
            continue
        state = (state * 1103515245 + 12345) & 0x7FFFFFFF
        normalized = ((state % 20001) - 10000) / 10000
        envelope = 0.5 + 0.5 * math.sin(2 * math.pi * 3 * index / sample_rate_hz)
        samples.append(int(9000 * envelope * normalized))
    return samples


def _compose_signal(segments: list[tuple[int, float, float]], *, amplitude: float) -> list[int]:
    sample_rate_hz = 16000
    full_scale = int(16000 * amplitude)
    samples: list[int] = []
    for frequency_hz, duration_s, level in segments:
        count = max(1, int(sample_rate_hz * duration_s))
        if level <= 0:
            samples.extend([0] * count)
            continue
        for index in range(count):
            envelope = math.sin(math.pi * index / max(1, count - 1))
            value = int(full_scale * level * envelope * math.sin(2 * math.pi * frequency_hz * index / sample_rate_hz))
            samples.append(value)
    return samples
