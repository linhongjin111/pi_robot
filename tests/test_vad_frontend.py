import math
import struct

from pi_voice_terminal.core.audio import pcm_rms
from pi_voice_terminal.core.audio_frontend import AudioFrontendProcessor
from pi_voice_terminal.core.vad import VadFactoryConfig, build_voice_activity_detector


def test_audio_frontend_noise_suppression_keeps_frame_size_and_reduces_noise_energy() -> None:
    processor = AudioFrontendProcessor(
        sample_rate_hz=16000,
        frame_ms=20,
        noise_suppression_enabled=True,
        noise_suppression_strength=0.7,
    )
    noise_frame = _noise_frame()

    first = processor.process_window(noise_frame)
    second = processor.process_window(noise_frame)

    assert len(first) == len(noise_frame)
    assert len(second) == len(noise_frame)
    assert pcm_rms(second) <= pcm_rms(noise_frame)


def test_build_voice_activity_detector_uses_webrtc_when_available(monkeypatch) -> None:
    class FakeVadInstance:
        def __init__(self, mode: int) -> None:
            self.mode = mode

        def is_speech(self, pcm_bytes: bytes, sample_rate_hz: int) -> bool:
            return sample_rate_hz == 16000 and len(pcm_bytes) == 640 and self.mode == 2

    class FakeVadModule:
        Vad = FakeVadInstance

    import pi_voice_terminal.core.vad as vad_module

    monkeypatch.setattr(vad_module, "_webrtcvad", FakeVadModule)
    detector, engine = build_voice_activity_detector(
        VadFactoryConfig(
            engine="webrtc",
            sample_rate_hz=16000,
            frame_ms=20,
            rms_threshold=500,
            webrtc_mode=2,
        )
    )

    assert engine == "webrtc"
    assert detector.is_speech(b"\x00\x00" * 320) is True


def test_build_voice_activity_detector_falls_back_to_energy_when_webrtc_missing(monkeypatch) -> None:
    import pi_voice_terminal.core.vad as vad_module

    monkeypatch.setattr(vad_module, "_webrtcvad", None)
    detector, engine = build_voice_activity_detector(
        VadFactoryConfig(
            engine="webrtc",
            sample_rate_hz=16000,
            frame_ms=20,
            rms_threshold=500,
            webrtc_mode=2,
        )
    )

    assert engine == "energy"
    assert detector.is_speech(_tone_frame(amplitude=6000)) is True
    assert detector.is_speech(_tone_frame(amplitude=150)) is False


def _tone_frame(*, amplitude: int, sample_rate_hz: int = 16000, frequency_hz: int = 220) -> bytes:
    sample_count = sample_rate_hz * 20 // 1000
    samples = [
        int(amplitude * math.sin(2 * math.pi * frequency_hz * index / sample_rate_hz))
        for index in range(sample_count)
    ]
    return struct.pack(f"<{len(samples)}h", *samples)


def _noise_frame(sample_rate_hz: int = 16000) -> bytes:
    sample_count = sample_rate_hz * 20 // 1000
    state = 29
    samples: list[int] = []
    for _ in range(sample_count):
        state = (state * 1664525 + 1013904223) & 0xFFFFFFFF
        samples.append(((state >> 8) % 5000) - 2500)
    return struct.pack(f"<{len(samples)}h", *samples)
