from __future__ import annotations

import numpy as np


class SpectralNoiseSuppressor:
    def __init__(
        self,
        *,
        sample_rate_hz: int,
        frame_ms: int,
        strength: float = 0.65,
        noise_floor: float = 0.12,
        smoothing: float = 0.93,
    ) -> None:
        self._sample_rate_hz = sample_rate_hz
        self._frame_ms = frame_ms
        self._strength = max(0.0, min(1.0, strength))
        self._noise_floor = max(0.01, min(0.5, noise_floor))
        self._smoothing = max(0.1, min(0.999, smoothing))
        self._frame_size = max(1, int(sample_rate_hz * frame_ms / 1000))
        self._n_fft = 1 << max(9, (self._frame_size - 1).bit_length())
        self._noise_profile = np.zeros(self._n_fft // 2 + 1, dtype=np.float32)

    def process(self, pcm_bytes: bytes) -> bytes:
        if not pcm_bytes:
            return b""

        samples = np.frombuffer(pcm_bytes, dtype="<i2").astype(np.float32)
        if samples.size == 0:
            return b""
        if samples.size != self._frame_size:
            if samples.size < self._frame_size:
                samples = np.pad(samples, (0, self._frame_size - samples.size))
            else:
                samples = samples[: self._frame_size]

        window = np.hanning(samples.size).astype(np.float32)
        windowed = samples * window
        spectrum = np.fft.rfft(windowed, n=self._n_fft)
        magnitude = np.abs(spectrum).astype(np.float32)
        phase = np.angle(spectrum)

        frame_energy = float(np.mean(np.abs(samples)))
        should_update_noise = frame_energy < 900
        if not np.any(self._noise_profile):
            self._noise_profile = magnitude
        elif should_update_noise:
            self._noise_profile = (
                self._smoothing * self._noise_profile + (1.0 - self._smoothing) * magnitude
            )

        reduced = magnitude - (self._strength * self._noise_profile)
        reduced = np.maximum(reduced, self._noise_floor * self._noise_profile)
        restored = np.fft.irfft(reduced * np.exp(1j * phase), n=self._n_fft)[: samples.size]
        restored = np.clip(restored, -32768, 32767).astype("<i2")
        return restored.tobytes()


class AudioFrontendProcessor:
    def __init__(
        self,
        *,
        sample_rate_hz: int,
        frame_ms: int,
        noise_suppression_enabled: bool,
        noise_suppression_strength: float,
    ) -> None:
        self._noise_suppressor = (
            SpectralNoiseSuppressor(
                sample_rate_hz=sample_rate_hz,
                frame_ms=frame_ms,
                strength=noise_suppression_strength,
            )
            if noise_suppression_enabled
            else None
        )

    def process_window(self, pcm_bytes: bytes) -> bytes:
        if self._noise_suppressor is None:
            return pcm_bytes
        return self._noise_suppressor.process(pcm_bytes)
