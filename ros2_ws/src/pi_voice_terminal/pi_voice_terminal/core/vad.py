from __future__ import annotations

from dataclasses import dataclass

from .audio import pcm_rms

try:
    import webrtcvad as _webrtcvad
except ImportError:  # pragma: no cover - exercised via fallback tests
    _webrtcvad = None


class VoiceActivityDetector:
    def is_speech(self, pcm_bytes: bytes) -> bool:
        raise NotImplementedError


class EnergyVoiceActivityDetector(VoiceActivityDetector):
    def __init__(self, *, rms_threshold: int) -> None:
        self._rms_threshold = max(1, rms_threshold)

    def is_speech(self, pcm_bytes: bytes) -> bool:
        return pcm_rms(pcm_bytes) >= self._rms_threshold


class WebRtcVoiceActivityDetector(VoiceActivityDetector):
    def __init__(
        self,
        *,
        sample_rate_hz: int,
        frame_ms: int,
        mode: int,
    ) -> None:
        if _webrtcvad is None:
            raise RuntimeError("webrtcvad is not installed")
        self._sample_rate_hz = sample_rate_hz
        self._frame_ms = frame_ms
        self._frame_bytes = sample_rate_hz * frame_ms // 1000 * 2
        self._vad = _webrtcvad.Vad(max(0, min(3, mode)))

    def is_speech(self, pcm_bytes: bytes) -> bool:
        if len(pcm_bytes) != self._frame_bytes:
            return False
        return bool(self._vad.is_speech(pcm_bytes, self._sample_rate_hz))


@dataclass(frozen=True)
class VadFactoryConfig:
    engine: str
    sample_rate_hz: int
    frame_ms: int
    rms_threshold: int
    webrtc_mode: int


def build_voice_activity_detector(config: VadFactoryConfig) -> tuple[VoiceActivityDetector, str]:
    engine = (config.engine or "energy").strip().lower()
    if engine == "webrtc":
        try:
            detector = WebRtcVoiceActivityDetector(
                sample_rate_hz=config.sample_rate_hz,
                frame_ms=config.frame_ms,
                mode=config.webrtc_mode,
            )
            return detector, "webrtc"
        except Exception:
            pass
    return EnergyVoiceActivityDetector(rms_threshold=config.rms_threshold), "energy"
