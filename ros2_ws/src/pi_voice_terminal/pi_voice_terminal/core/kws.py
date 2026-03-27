from __future__ import annotations

import math
import shutil
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .clients import WhisperHttpClient
from .wake_word import classify_wake_text


@dataclass(frozen=True)
class WakeWordDetection:
    detected: bool
    score: float = 0.0
    threshold: float = 0.0
    template_name: str = ""
    template_path: str = ""
    candidate_duration_ms: int = 0


@dataclass(frozen=True)
class WakeWordTemplate:
    name: str
    path: str
    duration_ms: int
    features: np.ndarray
    mean_zcr: float
    spectral_centroid: float


def bootstrap_wake_word_templates(
    *,
    template_dir: str,
    wake_log_dir: str,
    whisper: WhisperHttpClient,
    wake_phrase: str,
    wake_aliases: tuple[str, ...],
    max_templates: int,
    min_command_chars: int,
    max_edit_distance: int,
) -> int:
    target_dir = Path(template_dir)
    source_dir = Path(wake_log_dir)
    if not source_dir.exists():
        return 0

    target_dir.mkdir(parents=True, exist_ok=True)
    copied = 0
    for wav_path in sorted(source_dir.glob("*.wav"), key=lambda item: item.stat().st_mtime, reverse=True):
        if copied >= max_templates:
            break
        destination = target_dir / wav_path.name
        if destination.exists():
            copied += 1
            continue

        try:
            result = whisper.transcribe_file(str(wav_path), language="zh")
        except Exception:
            continue

        match = classify_wake_text(
            result.text,
            wake_phrase,
            min_command_chars=min_command_chars,
            aliases=wake_aliases,
            max_edit_distance=max_edit_distance,
        )
        if not match.detected or not match.needs_followup_audio:
            continue

        shutil.copy2(wav_path, destination)
        copied += 1

    return copied


class TemplateWakeWordEngine:
    def __init__(
        self,
        *,
        template_dir: str,
        threshold: float,
        sample_rate_hz: int = 16000,
        frame_ms: int = 20,
        hop_ms: int = 10,
        mel_bands: int = 24,
        min_duration_ms: int = 350,
        max_duration_ms: int = 2000,
    ) -> None:
        self._template_dir = Path(template_dir)
        self._threshold = max(0.05, min(0.99, threshold))
        self._sample_rate_hz = sample_rate_hz
        self._frame_ms = frame_ms
        self._hop_ms = hop_ms
        self._mel_bands = mel_bands
        self._min_duration_ms = max(200, min_duration_ms)
        self._max_duration_ms = max(self._min_duration_ms, max_duration_ms)
        self._templates: list[WakeWordTemplate] = []
        self._mel_filters = _build_mel_filterbank(
            sample_rate_hz=self._sample_rate_hz,
            n_fft=_n_fft(self._sample_rate_hz, self._frame_ms),
            mel_bands=self._mel_bands,
        )

    @property
    def template_count(self) -> int:
        return len(self._templates)

    @property
    def threshold(self) -> float:
        return self._threshold

    def reload(self) -> None:
        self._template_dir.mkdir(parents=True, exist_ok=True)
        templates: list[WakeWordTemplate] = []
        for wav_path in sorted(self._template_dir.glob("*.wav")):
            try:
                pcm = _read_wav_as_mono_pcm16(wav_path, sample_rate_hz=self._sample_rate_hz)
            except Exception:
                continue
            duration_ms = _duration_ms(len(pcm), self._sample_rate_hz)
            if duration_ms < self._min_duration_ms or duration_ms > self._max_duration_ms:
                continue
            features = _extract_keyword_features(
                pcm,
                sample_rate_hz=self._sample_rate_hz,
                frame_ms=self._frame_ms,
                hop_ms=self._hop_ms,
                mel_filters=self._mel_filters,
            )
            if features.size == 0:
                continue
            mean_zcr, spectral_centroid = _audio_signature(
                pcm,
                sample_rate_hz=self._sample_rate_hz,
            )
            templates.append(
                WakeWordTemplate(
                    name=wav_path.stem,
                    path=str(wav_path),
                    duration_ms=duration_ms,
                    features=features,
                    mean_zcr=mean_zcr,
                    spectral_centroid=spectral_centroid,
                )
            )
        self._templates = templates

    def detect_pcm(self, pcm_bytes: bytes) -> WakeWordDetection:
        if not self._templates or not pcm_bytes:
            return WakeWordDetection(detected=False, threshold=self._threshold)

        pcm = np.frombuffer(pcm_bytes, dtype="<i2")
        if pcm.size == 0:
            return WakeWordDetection(detected=False, threshold=self._threshold)

        candidate_duration_ms = _duration_ms(int(pcm.size), self._sample_rate_hz)
        if (
            candidate_duration_ms < self._min_duration_ms
            or candidate_duration_ms > self._max_duration_ms * 2
        ):
            return WakeWordDetection(
                detected=False,
                threshold=self._threshold,
                candidate_duration_ms=candidate_duration_ms,
            )

        candidate_features = _extract_keyword_features(
            pcm,
            sample_rate_hz=self._sample_rate_hz,
            frame_ms=self._frame_ms,
            hop_ms=self._hop_ms,
            mel_filters=self._mel_filters,
        )
        candidate_zcr, candidate_centroid = _audio_signature(
            pcm,
            sample_rate_hz=self._sample_rate_hz,
        )
        if candidate_features.size == 0:
            return WakeWordDetection(
                detected=False,
                threshold=self._threshold,
                candidate_duration_ms=candidate_duration_ms,
            )

        best_template: WakeWordTemplate | None = None
        best_score = 0.0
        for template in self._templates:
            ratio = candidate_duration_ms / max(1, template.duration_ms)
            if ratio < 0.55 or ratio > 1.8:
                continue
            score = _keyword_similarity(candidate_features, template.features)
            score *= _signature_penalty(
                candidate_zcr=candidate_zcr,
                candidate_centroid=candidate_centroid,
                template=template,
            )
            if score > best_score:
                best_score = score
                best_template = template

        if best_template is None:
            return WakeWordDetection(
                detected=False,
                score=0.0,
                threshold=self._threshold,
                candidate_duration_ms=candidate_duration_ms,
            )

        return WakeWordDetection(
            detected=best_score >= self._threshold,
            score=best_score,
            threshold=self._threshold,
            template_name=best_template.name,
            template_path=best_template.path,
            candidate_duration_ms=candidate_duration_ms,
        )


def _read_wav_as_mono_pcm16(path: Path, *, sample_rate_hz: int) -> np.ndarray:
    with wave.open(str(path), "rb") as reader:
        channels = reader.getnchannels()
        sample_width = reader.getsampwidth()
        wav_rate = reader.getframerate()
        frames = reader.readframes(reader.getnframes())

    if sample_width != 2:
        raise ValueError(f"unsupported sample width: {sample_width}")

    pcm = np.frombuffer(frames, dtype="<i2")
    if channels > 1:
        pcm = pcm.reshape(-1, channels)[:, 0]
    if wav_rate != sample_rate_hz:
        pcm = _resample_linear(pcm, wav_rate, sample_rate_hz)
    return pcm.astype(np.int16, copy=False)


def _resample_linear(samples: np.ndarray, source_rate_hz: int, target_rate_hz: int) -> np.ndarray:
    if source_rate_hz == target_rate_hz or samples.size == 0:
        return samples

    source_positions = np.arange(samples.size, dtype=np.float32)
    target_size = max(1, int(round(samples.size * target_rate_hz / source_rate_hz)))
    target_positions = np.linspace(0, max(0, samples.size - 1), num=target_size, dtype=np.float32)
    return np.interp(target_positions, source_positions, samples.astype(np.float32)).astype(np.int16)


def _duration_ms(sample_count: int, sample_rate_hz: int) -> int:
    return max(0, int(round((sample_count / max(1, sample_rate_hz)) * 1000)))


def _n_fft(sample_rate_hz: int, frame_ms: int) -> int:
    frame_size = max(1, int(sample_rate_hz * frame_ms / 1000))
    return 1 << max(9, math.ceil(math.log2(frame_size)))


def _extract_keyword_features(
    pcm: np.ndarray,
    *,
    sample_rate_hz: int,
    frame_ms: int,
    hop_ms: int,
    mel_filters: np.ndarray,
) -> np.ndarray:
    samples = pcm.astype(np.float32)
    if samples.size == 0:
        return np.empty((0, mel_filters.shape[0]), dtype=np.float32)

    peak = float(np.max(np.abs(samples))) or 1.0
    samples /= peak

    frame_size = max(1, int(sample_rate_hz * frame_ms / 1000))
    hop_size = max(1, int(sample_rate_hz * hop_ms / 1000))
    if samples.size < frame_size:
        samples = np.pad(samples, (0, frame_size - samples.size))

    frame_count = 1 + max(0, (samples.size - frame_size) // hop_size)
    if frame_count <= 0:
        return np.empty((0, mel_filters.shape[0]), dtype=np.float32)

    frames = np.stack(
        [samples[index * hop_size : index * hop_size + frame_size] for index in range(frame_count)],
        axis=0,
    )
    frames *= np.hamming(frame_size).astype(np.float32)

    n_fft = (mel_filters.shape[1] - 1) * 2
    spectrum = np.abs(np.fft.rfft(frames, n=n_fft, axis=1)) ** 2
    mel_spec = spectrum @ mel_filters.T
    features = np.log(mel_spec + 1e-6)
    delta = np.diff(features, axis=0, prepend=features[:1])
    energy = np.log(np.mean(frames**2, axis=1, keepdims=True) + 1e-6)

    combined = np.concatenate([features, delta, energy], axis=1)
    combined -= combined.mean(axis=0, keepdims=True)
    combined /= combined.std(axis=0, keepdims=True) + 1e-5
    return combined.astype(np.float32)


def _build_mel_filterbank(*, sample_rate_hz: int, n_fft: int, mel_bands: int) -> np.ndarray:
    def hz_to_mel(hz: float) -> float:
        return 2595.0 * math.log10(1.0 + hz / 700.0)

    def mel_to_hz(mel: float) -> float:
        return 700.0 * (10 ** (mel / 2595.0) - 1.0)

    mel_min = hz_to_mel(20.0)
    mel_max = hz_to_mel(sample_rate_hz / 2)
    mel_points = np.linspace(mel_min, mel_max, mel_bands + 2)
    hz_points = np.array([mel_to_hz(point) for point in mel_points], dtype=np.float32)
    bins = np.floor((n_fft + 1) * hz_points / sample_rate_hz).astype(int)

    filters = np.zeros((mel_bands, n_fft // 2 + 1), dtype=np.float32)
    for band in range(1, mel_bands + 1):
        left = max(0, bins[band - 1])
        center = max(left + 1, bins[band])
        right = max(center + 1, bins[band + 1])
        right = min(right, n_fft // 2 + 1)
        center = min(center, right - 1)

        for index in range(left, center):
            filters[band - 1, index] = (index - left) / max(1, center - left)
        for index in range(center, right):
            filters[band - 1, index] = (right - index) / max(1, right - center)

    return filters


def _keyword_similarity(candidate: np.ndarray, template: np.ndarray) -> float:
    diff = candidate[:, np.newaxis, :] - template[np.newaxis, :, :]
    cost = np.sqrt(np.mean(diff * diff, axis=2))
    distance = _dtw_distance(cost)
    score = 1.0 / (1.0 + max(0.0, distance))
    return float(score)


def _audio_signature(pcm: np.ndarray, *, sample_rate_hz: int) -> tuple[float, float]:
    samples = pcm.astype(np.float32)
    if samples.size == 0:
        return 0.0, 0.0

    peak = float(np.max(np.abs(samples))) or 1.0
    samples /= peak

    zcr = float(np.mean(np.abs(np.diff(np.signbit(samples)))))
    spectrum = np.abs(np.fft.rfft(samples * np.hamming(samples.size))) + 1e-6
    freqs = np.fft.rfftfreq(samples.size, d=1.0 / sample_rate_hz)
    centroid = float(np.sum(freqs * spectrum) / np.sum(spectrum))
    normalized_centroid = centroid / max(1.0, sample_rate_hz / 2)
    return zcr, normalized_centroid


def _signature_penalty(
    *,
    candidate_zcr: float,
    candidate_centroid: float,
    template: WakeWordTemplate,
) -> float:
    zcr_delta = abs(candidate_zcr - template.mean_zcr)
    centroid_delta = abs(candidate_centroid - template.spectral_centroid)
    return float(math.exp(-6.0 * zcr_delta) * math.exp(-10.0 * centroid_delta))


def _dtw_distance(cost: np.ndarray) -> float:
    rows, cols = cost.shape
    band = max(4, abs(rows - cols) + 6)
    dp = np.full((rows + 1, cols + 1), np.inf, dtype=np.float32)
    dp[0, 0] = 0.0

    for row in range(1, rows + 1):
        col_start = max(1, row - band)
        col_end = min(cols, row + band)
        for col in range(col_start, col_end + 1):
            dp[row, col] = cost[row - 1, col - 1] + min(
                dp[row - 1, col],
                dp[row, col - 1],
                dp[row - 1, col - 1],
            )

    return float(dp[rows, cols] / max(1, rows + cols))
