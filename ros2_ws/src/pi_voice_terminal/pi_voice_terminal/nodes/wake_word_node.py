from __future__ import annotations

import subprocess
from pathlib import Path
from threading import Event, Thread
from time import monotonic, sleep
from uuid import uuid4

from std_msgs.msg import String

from ._ros import Node, rclpy, require_rclpy
from ..core.audio import (
    build_arecord_stream_command,
    collect_voiced_segments,
    iter_voice_windows,
    write_pcm_wav,
)
from ..core.clients import WhisperHttpClient
from ..core.config import EndpointConfig
from ..core.envelopes import AsrTextEnvelope, now_ms
from ..core.topics import ASSISTANT_ASR_TEXT_TOPIC, ASSISTANT_WAKE_EVENT_TOPIC
from ..core.wake_word import strip_wake_phrase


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

        if self._config.wake_word_enabled:
            self._worker = Thread(target=self._run_loop, name="wake-word-listener", daemon=True)
            self._worker.start()
            self.get_logger().info(
                f"wake_word_node enabled phrase={self._config.wake_word_phrase!r} "
                f"window={self._config.wake_word_window_seconds}s"
            )
        else:
            self.get_logger().info("wake_word_node disabled by ASSISTANT_WAKE_WORD_ENABLED=false")

    def destroy_node(self) -> bool:
        self._stop_event.set()
        if self._worker and self._worker.is_alive():
            self._worker.join(timeout=2.0)
        return super().destroy_node()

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
            sample_rate_hz=self._config.audio_sample_rate_hz,
            channels=self._config.audio_channels,
        )
        frame_bytes = (
            self._config.audio_sample_rate_hz
            * self._config.audio_channels
            * 2
            * self._config.wake_word_window_seconds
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
                chunk = process.stdout.read(frame_bytes)
                if len(chunk) < frame_bytes:
                    raise RuntimeError("audio stream ended unexpectedly")
                self._process_pcm_window(chunk)
        finally:
            process.terminate()
            try:
                process.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                process.kill()

    def _process_pcm_window(self, pcm_stream: bytes) -> None:
        windows = iter_voice_windows(
            pcm_stream,
            sample_rate_hz=self._config.audio_sample_rate_hz,
            channels=self._config.audio_channels,
            frame_ms=self._config.vad_frame_ms,
        )
        segments = collect_voiced_segments(
            windows,
            rms_threshold=self._config.vad_rms_threshold,
            preroll_windows=max(0, self._config.vad_preroll_ms // self._config.vad_frame_ms),
            trailing_silence_windows=max(
                1,
                self._config.wake_word_trailing_silence_ms // self._config.vad_frame_ms,
            ),
            max_segment_windows=max(
                1,
                self._config.wake_word_window_seconds * 1000 // self._config.vad_frame_ms,
            ),
        )
        for segment in segments:
            self._process_voiced_segment(segment)

    def _process_voiced_segment(self, pcm_bytes: bytes) -> None:
        now = monotonic()
        if (now - self._last_wake_at) * 1000 < self._config.wake_word_cooldown_ms:
            return

        session_id = uuid4().hex
        session_started_at_ms = now_ms()
        audio_path = self._wake_dir / f"{session_id}.wav"
        write_pcm_wav(
            str(audio_path),
            pcm_bytes,
            sample_rate_hz=self._config.audio_sample_rate_hz,
            channels=self._config.audio_channels,
        )

        started = monotonic()
        result = self._client.transcribe_file(str(audio_path), language="zh")
        stripped_text = strip_wake_phrase(result.text, self._config.wake_word_phrase)
        if len(stripped_text) < self._config.wake_word_min_chars:
            return

        self._last_wake_at = monotonic()
        envelope = AsrTextEnvelope(
            session_id=session_id,
            text=stripped_text,
            created_at_ms=now_ms(),
            session_started_at_ms=session_started_at_ms,
            latency_ms=int((monotonic() - started) * 1000),
            source_file=str(audio_path),
            language=result.language,
            trigger="wake_word",
            wake_phrase=self._config.wake_word_phrase,
        )
        self._wake_publisher.publish(String(data=envelope.to_json()))
        self._asr_publisher.publish(String(data=envelope.to_json()))
        self.get_logger().info(
            f"wake_word_detected phrase={self._config.wake_word_phrase!r} text={stripped_text!r}"
        )
def main(args: list[str] | None = None) -> None:
    require_rclpy()
    rclpy.init(args=args)
    node = WakeWordNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()
