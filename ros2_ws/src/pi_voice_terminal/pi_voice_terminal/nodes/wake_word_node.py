from __future__ import annotations

import subprocess
from collections import deque
from pathlib import Path
from threading import Event, Thread
from time import monotonic, sleep
from typing import BinaryIO
from uuid import uuid4

from std_msgs.msg import String

from ._ros import Node, rclpy, require_rclpy
from ..core.audio import (
    alsa_sample_width_bytes,
    build_arecord_stream_command,
    convert_pcm_to_s16_mono,
    pcm_rms,
    write_pcm_wav,
)
from ..core.clients import WhisperHttpClient
from ..core.config import EndpointConfig
from ..core.envelopes import AsrTextEnvelope, PlaybackStateEnvelope, TtsRequestEnvelope, now_ms
from ..core.topics import (
    ASSISTANT_ASR_TEXT_TOPIC,
    ASSISTANT_PLAYBACK_STATE_TOPIC,
    ASSISTANT_TTS_TEXT_TOPIC,
    ASSISTANT_WAKE_EVENT_TOPIC,
)
from ..core.wake_word import WakeWordMatch, classify_wake_text, looks_like_non_speech_text


class WakeWordNode(Node):
    def __init__(self) -> None:
        super().__init__("wake_word_node")
        self._config = EndpointConfig.from_env()
        self._client = WhisperHttpClient(self._config.whisper_base_url)
        self._asr_publisher = self.create_publisher(String, ASSISTANT_ASR_TEXT_TOPIC, 10)
        self._wake_publisher = self.create_publisher(String, ASSISTANT_WAKE_EVENT_TOPIC, 10)
        self._wake_dir = Path(self._config.assistant_log_dir) / "wake_word"
        self._wake_dir.mkdir(parents=True, exist_ok=True)
        self._stop_event = Event()
        self._worker: Thread | None = None
        self._last_wake_at = 0.0
        self._playback_active = False
        self._playback_suppressed_until = 0.0
        self._noise_suppressed_until = 0.0
        self._source_window_bytes = self._compute_source_window_bytes()
        self._preroll_windows = max(0, self._config.vad_preroll_ms // self._config.vad_frame_ms)
        self._trailing_silence_windows = max(
            1, self._config.wake_word_trailing_silence_ms // self._config.vad_frame_ms
        )
        self._playback_subscription = self.create_subscription(
            String, ASSISTANT_PLAYBACK_STATE_TOPIC, self._handle_playback_state, 10
        )
        self._tts_subscription = self.create_subscription(
            String, ASSISTANT_TTS_TEXT_TOPIC, self._handle_tts_request, 10
        )

        if self._config.wake_word_enabled:
            self._worker = Thread(target=self._run_loop, name="wake-word-listener", daemon=True)
            self._worker.start()
            aliases_text = ",".join(self._config.wake_word_aliases) or "-"
            self.get_logger().info(
                f"wake_word_node enabled phrase={self._config.wake_word_phrase!r} "
                f"aliases={aliases_text!r} "
                f"max_edit_distance={self._config.wake_word_max_edit_distance} "
                f"playback_suppress_ms={self._config.wake_word_playback_suppress_ms} "
                f"noise_cooldown_ms={self._config.wake_word_noise_cooldown_ms} "
                f"followup_timeout={self._config.wake_word_followup_timeout_seconds}s "
                f"trailing_silence_ms={self._config.wake_word_trailing_silence_ms}"
            )
        else:
            self.get_logger().info("wake_word_node disabled by ASSISTANT_WAKE_WORD_ENABLED=false")

    def destroy_node(self) -> bool:
        self._stop_event.set()
        if self._worker and self._worker.is_alive():
            self._worker.join(timeout=2.0)
        return super().destroy_node()

    def _compute_source_window_bytes(self) -> int:
        samples_per_window = max(
            1,
            int(self._config.audio_capture_source_sample_rate_hz * self._config.vad_frame_ms / 1000),
        )
        sample_width = alsa_sample_width_bytes(self._config.audio_capture_source_sample_format)
        return samples_per_window * self._config.audio_capture_source_channels * sample_width

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self._listen_once()
            except Exception as exc:
                self.get_logger().error(f"wake word listener error: {exc}")
                sleep(1.0)

    def _listen_once(self) -> None:
        command = build_arecord_stream_command(
            device=self._config.audio_capture_device,
            sample_rate_hz=self._config.audio_capture_source_sample_rate_hz,
            channels=self._config.audio_capture_source_channels,
            sample_format=self._config.audio_capture_source_sample_format,
        )
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        try:
            if process.stdout is None:
                raise RuntimeError("wake word stream stdout unavailable")

            while not self._stop_event.is_set():
                segment = self._read_next_voice_segment(process.stdout)
                if not segment:
                    continue
                self._handle_wake_candidate(process.stdout, segment)
        finally:
            process.terminate()
            try:
                process.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                process.kill()

    def _handle_playback_state(self, msg: String) -> None:
        envelope = PlaybackStateEnvelope.from_json(msg.data)
        now = monotonic()
        if envelope.state in {"synthesized", "playing"}:
            self._playback_active = True
            self._playback_suppressed_until = max(
                self._playback_suppressed_until,
                now + (self._config.wake_word_playback_suppress_ms / 1000),
            )
            return

        if envelope.state in {"completed", "failed"}:
            self._playback_active = False
            self._playback_suppressed_until = max(
                self._playback_suppressed_until,
                now + (self._config.wake_word_playback_suppress_ms / 1000),
            )

    def _handle_tts_request(self, msg: String) -> None:
        del msg
        self._playback_active = True
        self._playback_suppressed_until = max(
            self._playback_suppressed_until,
            monotonic() + (self._config.wake_word_playback_suppress_ms / 1000),
        )

    def _wake_detection_suppressed(self) -> bool:
        if self._playback_active:
            return True
        now = monotonic()
        return now < self._playback_suppressed_until or now < self._noise_suppressed_until

    def _handle_wake_candidate(self, stream: BinaryIO, pcm_bytes: bytes) -> None:
        if self._wake_detection_suppressed():
            return

        now = monotonic()
        if (now - self._last_wake_at) * 1000 < self._config.wake_word_cooldown_ms:
            return

        session_id = uuid4().hex
        session_started_at_ms = now_ms()
        wake_audio_path = self._write_segment_wav(pcm_bytes)
        started = monotonic()
        result = self._client.transcribe_file(str(wake_audio_path), language="zh")
        match = classify_wake_text(
            result.text,
            self._config.wake_word_phrase,
            min_command_chars=self._config.wake_word_min_chars,
            aliases=self._config.wake_word_aliases,
            max_edit_distance=self._config.wake_word_max_edit_distance,
        )
        if not match.detected:
            candidate_text = result.text.strip()
            if candidate_text:
                if looks_like_non_speech_text(candidate_text):
                    self._noise_suppressed_until = max(
                        self._noise_suppressed_until,
                        monotonic() + (self._config.wake_word_noise_cooldown_ms / 1000),
                    )
                    self.get_logger().info(
                        f"wake_candidate_noise text={candidate_text!r} "
                        f"cooldown_ms={self._config.wake_word_noise_cooldown_ms}"
                    )
                else:
                    self.get_logger().info(f"wake_candidate_miss text={candidate_text!r}")
            return

        self._last_wake_at = monotonic()
        self._publish_wake_event(
            match,
            wake_audio_path,
            started,
            session_id=session_id,
            session_started_at_ms=session_started_at_ms,
        )

        if match.command_text and not match.needs_followup_audio:
            self._publish_asr_text(
                session_id=session_id,
                session_started_at_ms=session_started_at_ms,
                text=match.command_text,
                audio_path=wake_audio_path,
                started=started,
                trigger="wake_word_inline",
            )
            return

        followup_pcm = self._read_next_voice_segment(
            stream,
            timeout_s=self._config.wake_word_followup_timeout_seconds,
        )
        if not followup_pcm:
            self.get_logger().info("wake word detected but no follow-up speech captured")
            return

        followup_audio_path = self._write_segment_wav(followup_pcm)
        self._publish_transcribed_followup(
            followup_audio_path,
            session_id=session_id,
            session_started_at_ms=session_started_at_ms,
        )

    def _publish_wake_event(
        self,
        match: WakeWordMatch,
        audio_path: Path,
        started: float,
        *,
        session_id: str,
        session_started_at_ms: int,
    ) -> None:
        envelope = AsrTextEnvelope(
            session_id=session_id,
            text=match.command_text,
            created_at_ms=now_ms(),
            session_started_at_ms=session_started_at_ms,
            latency_ms=int((monotonic() - started) * 1000),
            source_file=str(audio_path),
            language="zh",
            trigger="wake_word_detected",
            wake_phrase=self._config.wake_word_phrase,
        )
        self._wake_publisher.publish(String(data=envelope.to_json()))
        self.get_logger().info(
            f"wake_word_detected phrase={self._config.wake_word_phrase!r} "
            f"matched_phrase={match.matched_phrase!r} "
            f"match_mode={match.match_mode} "
            f"inline_text={match.command_text!r}"
        )

    def _publish_transcribed_followup(
        self,
        audio_path: Path,
        *,
        session_id: str,
        session_started_at_ms: int,
    ) -> None:
        started = monotonic()
        result = self._client.transcribe_file(str(audio_path), language="zh")
        self._publish_asr_text(
            session_id=session_id,
            session_started_at_ms=session_started_at_ms,
            text=result.text.strip(),
            audio_path=audio_path,
            started=started,
            trigger="wake_word_followup",
            language=result.language,
        )

    def _publish_asr_text(
        self,
        *,
        session_id: str,
        session_started_at_ms: int,
        text: str,
        audio_path: Path,
        started: float,
        trigger: str,
        language: str | None = "zh",
    ) -> None:
        envelope = AsrTextEnvelope(
            session_id=session_id,
            text=text,
            created_at_ms=now_ms(),
            session_started_at_ms=session_started_at_ms,
            latency_ms=int((monotonic() - started) * 1000),
            source_file=str(audio_path),
            language=language,
            trigger=trigger,
            wake_phrase=self._config.wake_word_phrase,
        )
        self._asr_publisher.publish(String(data=envelope.to_json()))
        self.get_logger().info(f"wake_word_session trigger={trigger} text={text!r}")

    def _read_next_voice_segment(self, stream: BinaryIO, timeout_s: float | None = None) -> bytes | None:
        deadline = monotonic() + timeout_s if timeout_s is not None else None
        prebuffer: deque[bytes] = deque(maxlen=self._preroll_windows)
        current: list[bytes] = []
        voiced_windows = 0
        trailing_silence = 0
        max_segment_windows = max(
            1,
            (self._config.wake_word_followup_timeout_seconds * 1000) // self._config.vad_frame_ms,
        )

        while not self._stop_event.is_set():
            if deadline is not None and monotonic() > deadline:
                return None

            window = stream.read(self._source_window_bytes)
            if len(window) < self._source_window_bytes:
                raise RuntimeError("audio stream ended unexpectedly")

            converted_window = convert_pcm_to_s16_mono(
                window,
                input_sample_format=self._config.audio_capture_source_sample_format,
                input_channels=self._config.audio_capture_source_channels,
                input_sample_rate_hz=self._config.audio_capture_source_sample_rate_hz,
                output_sample_rate_hz=self._config.audio_sample_rate_hz,
                channel_select=self._config.audio_capture_channel_select,
            )
            if self._wake_detection_suppressed():
                prebuffer.clear()
                current = []
                voiced_windows = 0
                trailing_silence = 0
                continue
            is_voiced = pcm_rms(converted_window) >= self._config.vad_rms_threshold
            if current:
                current.append(converted_window)
                if is_voiced:
                    voiced_windows += 1
                    trailing_silence = 0
                else:
                    trailing_silence += 1

                if len(current) >= max_segment_windows:
                    if voiced_windows >= 2:
                        return b"".join(current)
                    current = []
                    prebuffer.clear()
                    voiced_windows = 0
                    trailing_silence = 0
                    continue

                if trailing_silence > self._trailing_silence_windows:
                    if voiced_windows < 2:
                        current = []
                        prebuffer.clear()
                        voiced_windows = 0
                        trailing_silence = 0
                        continue

                    keep_count = max(
                        0,
                        len(current) - (trailing_silence - self._trailing_silence_windows),
                    )
                    return b"".join(current[:keep_count])
            else:
                prebuffer.append(converted_window)
                if is_voiced:
                    current = list(prebuffer)
                    voiced_windows = 1
                    trailing_silence = 0

        return None

    def _write_segment_wav(self, pcm_bytes: bytes) -> Path:
        session_id = uuid4().hex
        audio_path = self._wake_dir / f"{session_id}.wav"
        write_pcm_wav(
            str(audio_path),
            pcm_bytes,
            sample_rate_hz=self._config.audio_sample_rate_hz,
            channels=self._config.audio_channels,
        )
        return audio_path


def main(args: list[str] | None = None) -> None:
    require_rclpy()
    rclpy.init(args=args)
    node = WakeWordNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()
