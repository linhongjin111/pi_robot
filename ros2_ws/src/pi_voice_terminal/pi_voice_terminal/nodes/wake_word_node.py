from __future__ import annotations

import subprocess
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from threading import Event, Lock, Thread
from time import monotonic, sleep
from typing import BinaryIO
from uuid import uuid4

from std_msgs.msg import String

from ._ros import Node, rclpy, require_rclpy
from ..core.audio import (
    alsa_sample_width_bytes,
    build_arecord_stream_command,
    convert_pcm_to_s16_mono,
    write_pcm_wav,
)
from ..core.audio_frontend import AudioFrontendProcessor
from ..core.clients import WhisperHttpClient
from ..core.config import EndpointConfig
from ..core.envelopes import (
    AssistantStateEnvelope,
    AsrTextEnvelope,
    PlaybackStateEnvelope,
    TtsRequestEnvelope,
    now_ms,
)
from ..core.kws import TemplateWakeWordEngine, bootstrap_wake_word_templates
from ..core.kws_sherpa import SherpaOnnxWakeWordDetector, resolve_sherpa_wake_assets
from ..core.live_asr import finalize_timeout_seconds
from ..core.playback_control import wake_detection_suppressed
from ..core.topics import (
    ASSISTANT_PLAYBACK_STATE_TOPIC,
    ASSISTANT_STATE_TOPIC,
    ASSISTANT_TTS_TEXT_TOPIC,
    ASSISTANT_WAKE_EVENT_TOPIC,
)
from ..core.vad import VadFactoryConfig, build_voice_activity_detector
from ..core.wake_word import classify_wake_text, looks_like_non_speech_text


ACTIVE_PLAYBACK_STATES = {
    "synthesized",
    "tts_task_started",
    "tts_first_audio",
    "playing",
    "chunk_playing",
}
TERMINAL_PLAYBACK_STATES = {"completed", "failed", "interrupted"}


@dataclass(frozen=True)
class WakeFrontendTrigger:
    session_id: str
    session_started_at_ms: int
    audio_path: str
    latency_ms: int
    trigger: str


class WakeWordNode(Node):
    def __init__(self) -> None:
        super().__init__("wake_word_node")
        self._config = EndpointConfig.from_env()
        self._wake_dir = Path(self._config.assistant_log_dir) / "wake_word"
        self._wake_dir.mkdir(parents=True, exist_ok=True)
        self._wake_template_dir = Path(
            self._config.wake_word_template_dir or (self._wake_dir.parent / "wake_word_templates")
        )
        self._wake_template_dir.mkdir(parents=True, exist_ok=True)

        self._audio_frontend = AudioFrontendProcessor(
            sample_rate_hz=self._config.audio_sample_rate_hz,
            frame_ms=self._config.vad_frame_ms,
            noise_suppression_enabled=self._config.noise_suppression_enabled,
            noise_suppression_strength=self._config.noise_suppression_strength,
        )
        self._voice_activity_detector, self._active_vad_engine = build_voice_activity_detector(
            VadFactoryConfig(
                engine=self._config.assistant_vad_engine,
                sample_rate_hz=self._config.audio_sample_rate_hz,
                frame_ms=self._config.vad_frame_ms,
                rms_threshold=self._config.vad_rms_threshold,
                webrtc_mode=self._config.webrtc_vad_mode,
            )
        )

        self._whisper: WhisperHttpClient | None = None
        self._template_kws: TemplateWakeWordEngine | None = None
        self._sherpa_kws: SherpaOnnxWakeWordDetector | None = None
        self._active_wake_word_engine = self._initialize_wake_word_engine()

        self._wake_publisher = self.create_publisher(String, ASSISTANT_WAKE_EVENT_TOPIC, 10)
        self._playback_subscription = self.create_subscription(
            String, ASSISTANT_PLAYBACK_STATE_TOPIC, self._handle_playback_state, 10
        )
        self._tts_subscription = self.create_subscription(
            String, ASSISTANT_TTS_TEXT_TOPIC, self._handle_tts_request, 10
        )
        self._state_subscription = self.create_subscription(
            String, ASSISTANT_STATE_TOPIC, self._handle_assistant_state, 10
        )

        self._stop_event = Event()
        self._worker: Thread | None = None
        self._assistant_state = "IDLE"
        self._assistant_state_changed_at = monotonic()
        self._last_wake_at = 0.0
        self._handoff_blocked_until = 0.0
        self._playback_active = False
        self._playback_suppressed_until = 0.0
        self._playback_lock = Lock()
        self._pending_tts_requests = 0
        self._pending_tts_deadline = 0.0
        self._playback_started = False
        self._noise_suppressed_until = 0.0
        self._source_window_bytes = self._compute_source_window_bytes()
        self._processed_window_bytes = self._compute_processed_window_bytes()
        self._wake_preroll_windows = max(1, self._config.wake_word_preroll_ms // self._config.vad_frame_ms)
        self._wake_handoff_windows = max(0, self._config.wake_word_handoff_ms // self._config.vad_frame_ms)
        self._trailing_silence_windows = max(
            1,
            self._config.wake_word_trailing_silence_ms // self._config.vad_frame_ms,
        )

        if self._config.wake_word_enabled:
            self._worker = Thread(target=self._run_loop, name="wake-front-end", daemon=True)
            self._worker.start()

        self.get_logger().info(
            "wake_word_node started; "
            f"enabled={self._config.wake_word_enabled} "
            f"wake_engine={self._active_wake_word_engine} "
            f"vad_engine={self._active_vad_engine} "
            f"preroll_ms={self._config.wake_word_preroll_ms} "
            f"handoff_ms={self._config.wake_word_handoff_ms}"
        )

    def destroy_node(self) -> bool:
        self._stop_event.set()
        if self._worker and self._worker.is_alive():
            self._worker.join(timeout=2.0)
        return super().destroy_node()

    def _initialize_wake_word_engine(self) -> str:
        requested = (self._config.assistant_wake_word_engine or "auto").strip().lower() or "auto"
        if requested not in {"auto", "sherpa_onnx", "template_kws", "whisper_fallback"}:
            requested = "auto"

        if requested in {"auto", "sherpa_onnx"}:
            try:
                assets = resolve_sherpa_wake_assets(
                    self._config,
                    keywords_dir=str(self._wake_dir),
                )
                self._sherpa_kws = SherpaOnnxWakeWordDetector(
                    sample_rate_hz=self._config.audio_sample_rate_hz,
                    assets=assets,
                    provider=self._config.wake_word_sherpa_provider,
                    num_threads=self._config.wake_word_sherpa_num_threads,
                    keywords_score=self._config.wake_word_sherpa_keywords_score,
                    keywords_threshold=self._config.wake_word_sherpa_keywords_threshold,
                    max_active_paths=self._config.wake_word_sherpa_max_active_paths,
                    num_trailing_blanks=self._config.wake_word_sherpa_num_trailing_blanks,
                )
                return "sherpa_onnx"
            except Exception as exc:
                self.get_logger().warning(f"sherpa wake init failed: {exc}")
                if requested == "sherpa_onnx":
                    return "sherpa_onnx_unavailable"

        if requested in {"auto", "template_kws"}:
            detector = TemplateWakeWordEngine(
                template_dir=str(self._wake_template_dir),
                threshold=self._config.wake_word_kws_threshold,
                sample_rate_hz=self._config.audio_sample_rate_hz,
                frame_ms=self._config.vad_frame_ms,
            )
            detector.reload()
            if detector.template_count == 0:
                try:
                    whisper = self._ensure_whisper()
                    bootstrapped = bootstrap_wake_word_templates(
                        template_dir=str(self._wake_template_dir),
                        wake_log_dir=str(self._wake_dir),
                        whisper=whisper,
                        wake_phrase=self._config.wake_word_phrase,
                        wake_aliases=self._config.wake_word_aliases,
                        max_templates=self._config.wake_word_kws_bootstrap_limit,
                        min_command_chars=self._config.wake_word_min_chars,
                        max_edit_distance=self._config.wake_word_max_edit_distance,
                    )
                    if bootstrapped > 0:
                        detector.reload()
                except Exception as exc:
                    self.get_logger().warning(f"wake template bootstrap failed: {exc}")
            if detector.template_count > 0:
                self._template_kws = detector
                return "template_kws"
            if requested == "template_kws":
                return "template_kws_unavailable"

        if requested in {"auto", "whisper_fallback"}:
            self._ensure_whisper()
            return "whisper_fallback"

        return "disabled"

    def _ensure_whisper(self) -> WhisperHttpClient:
        if self._whisper is None:
            self._whisper = WhisperHttpClient(self._config.whisper_base_url)
        return self._whisper

    def _compute_source_window_bytes(self) -> int:
        samples_per_window = max(
            1,
            int(self._config.audio_capture_source_sample_rate_hz * self._config.vad_frame_ms / 1000),
        )
        sample_width = alsa_sample_width_bytes(self._config.audio_capture_source_sample_format)
        return samples_per_window * self._config.audio_capture_source_channels * sample_width

    def _compute_processed_window_bytes(self) -> int:
        samples_per_window = max(
            1,
            int(self._config.audio_sample_rate_hz * self._config.vad_frame_ms / 1000),
        )
        return samples_per_window * self._config.audio_channels * 2

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            if self._active_wake_word_engine in {
                "disabled",
                "sherpa_onnx_unavailable",
                "template_kws_unavailable",
            }:
                sleep(1.0)
                continue
            if self._capture_blocked():
                self._reset_detectors()
                sleep(0.05)
                continue
            try:
                trigger = self._listen_once()
            except Exception as exc:
                self.get_logger().error(f"wake front-end error: {exc}")
                self._reset_detectors()
                sleep(1.0)
                continue
            if trigger is None:
                continue
            self._publish_wake_event(trigger)

    def _listen_once(self) -> WakeFrontendTrigger | None:
        if self._active_wake_word_engine == "sherpa_onnx" and self._sherpa_kws is not None:
            return self._listen_streaming_kws_once()
        return self._listen_segmented_fallback_once()

    def _listen_streaming_kws_once(self) -> WakeFrontendTrigger | None:
        if self._sherpa_kws is None:
            return None

        self._sherpa_kws.reset()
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

            preroll: deque[bytes] = deque(maxlen=self._wake_preroll_windows)
            while not self._stop_event.is_set() and not self._capture_blocked():
                processed_window = self._read_processed_window(process.stdout)
                if not processed_window:
                    continue
                preroll.append(processed_window)

                if self._wake_detection_suppressed():
                    preroll.clear()
                    self._sherpa_kws.reset()
                    continue
                if self._wake_on_cooldown():
                    continue

                detection = self._sherpa_kws.detect_pcm(processed_window)
                if not detection.detected:
                    continue

                trigger_windows = list(preroll)
                for _ in range(self._wake_handoff_windows):
                    if self._stop_event.is_set() or self._capture_blocked():
                        break
                    extra_window = self._read_processed_window(process.stdout)
                    if extra_window:
                        trigger_windows.append(extra_window)

                session_id = uuid4().hex
                session_started_at_ms = now_ms()
                audio_path = self._write_segment_wav(
                    pcm_bytes=b"".join(trigger_windows) or processed_window
                )
                self._last_wake_at = monotonic()
                self.get_logger().info(
                    f"wake detected by sherpa_onnx keyword={detection.keyword!r} score={detection.score:.3f}"
                )
                return WakeFrontendTrigger(
                    session_id=session_id,
                    session_started_at_ms=session_started_at_ms,
                    audio_path=str(audio_path),
                    latency_ms=0,
                    trigger="wake_word_sherpa_onnx",
                )
        finally:
            process.terminate()
            try:
                process.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=1.0)

        return None

    def _listen_segmented_fallback_once(self) -> WakeFrontendTrigger | None:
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

            while not self._stop_event.is_set() and not self._capture_blocked():
                segment = self._read_next_voice_segment(process.stdout)
                if not segment or self._wake_on_cooldown():
                    continue
                audio_path = self._write_segment_wav(pcm_bytes=segment)
                if not self._match_segment_for_wake(audio_path=audio_path, pcm_bytes=segment):
                    continue
                session_id = uuid4().hex
                session_started_at_ms = now_ms()
                self._last_wake_at = monotonic()
                return WakeFrontendTrigger(
                    session_id=session_id,
                    session_started_at_ms=session_started_at_ms,
                    audio_path=str(audio_path),
                    latency_ms=0,
                    trigger=f"wake_word_{self._active_wake_word_engine}",
                )
        finally:
            process.terminate()
            try:
                process.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=1.0)

        return None

    def _handle_playback_state(self, msg: String) -> None:
        envelope = PlaybackStateEnvelope.from_json(msg.data)
        now = monotonic()
        state = envelope.state.strip().lower()
        if state in ACTIVE_PLAYBACK_STATES:
            with self._playback_lock:
                self._playback_active = True
                self._playback_started = True
                self._pending_tts_deadline = max(
                    self._pending_tts_deadline,
                    now + self._active_playback_hold_seconds(envelope.text_chars),
                )
                self._extend_playback_suppression(now)
            return

        if state in TERMINAL_PLAYBACK_STATES:
            with self._playback_lock:
                if self._pending_tts_requests > 0:
                    self._pending_tts_requests -= 1
                self._playback_active = self._pending_tts_requests > 0
                if self._pending_tts_requests <= 0:
                    self._pending_tts_requests = 0
                    self._pending_tts_deadline = 0.0
                    self._playback_started = False
                else:
                    self._playback_started = False
                    self._pending_tts_deadline = now + self._pending_tts_hold_seconds()
                self._extend_playback_suppression(now)

    def _handle_tts_request(self, msg: String) -> None:
        try:
            TtsRequestEnvelope.from_json(msg.data)
        except Exception:
            return
        with self._playback_lock:
            self._pending_tts_requests += 1
            self._playback_active = True
            self._pending_tts_deadline = max(
                self._pending_tts_deadline,
                monotonic() + self._pending_tts_hold_seconds(),
            )
            self._extend_playback_suppression(monotonic())

    def _pending_tts_hold_seconds(self) -> float:
        return max(2.5, (self._config.wake_word_playback_suppress_ms / 1000) + 1.0)

    def _active_playback_hold_seconds(self, text_chars: int) -> float:
        estimated_seconds = max(0, text_chars) * 0.5 + 4.0
        return max(8.0, min(90.0, estimated_seconds))

    def _idle_pending_tts_hold_seconds(self) -> float:
        return self._pending_tts_hold_seconds()

    def _extend_playback_suppression(self, now: float) -> None:
        self._playback_suppressed_until = max(
            self._playback_suppressed_until,
            now + (self._config.wake_word_playback_suppress_ms / 1000),
        )

    def _expire_stale_playback_gate(self, now: float) -> None:
        with self._playback_lock:
            if (
                self._pending_tts_requests > 0
                and self._pending_tts_deadline > 0
                and now > self._pending_tts_deadline
            ):
                self.get_logger().warning(
                    "forcing wake playback gate recovery from stale pending TTS "
                    f"count={self._pending_tts_requests}"
                )
                self._pending_tts_requests = 0
                self._pending_tts_deadline = 0.0
                self._playback_started = False
                self._playback_active = False

    def _handle_assistant_state(self, msg: String) -> None:
        try:
            envelope = AssistantStateEnvelope.from_json(msg.data)
        except Exception:
            return
        self._assistant_state = envelope.state_to.strip().upper() or self._assistant_state
        self._assistant_state_changed_at = monotonic()
        if self._assistant_state == "IDLE":
            self._handoff_blocked_until = 0.0
            self._noise_suppressed_until = 0.0
            with self._playback_lock:
                if self._pending_tts_requests > 0 and not self._playback_started:
                    self._pending_tts_deadline = min(
                        self._pending_tts_deadline or float("inf"),
                        monotonic() + self._idle_pending_tts_hold_seconds(),
                    )
            self._reset_detectors()
            return
        if self._capture_blocked():
            self._reset_detectors()

    def _capture_blocked(self) -> bool:
        now = monotonic()
        self._expire_stale_playback_gate(now)
        if now < self._handoff_blocked_until:
            return True
        if (
            self._assistant_state in {"LISTENING", "ENDPOINTING", "ASR_RUNNING", "THINKING"}
            and now - self._assistant_state_changed_at
            > self._stale_busy_state_recovery_seconds()
        ):
            self.get_logger().warning(
                f"forcing wake listener recovery from stale state={self._assistant_state}"
            )
            self._assistant_state = "IDLE"
            self._assistant_state_changed_at = monotonic()
            self._handoff_blocked_until = 0.0
            self._noise_suppressed_until = 0.0
            self._reset_detectors()
            return False
        if self._assistant_state in {"LISTENING", "ENDPOINTING", "ASR_RUNNING", "THINKING", "EXECUTING"}:
            return True
        if self._assistant_state == "SPEAKING" and not self._config.barge_in_enabled:
            return True
        return False

    def _stale_busy_state_recovery_seconds(self) -> float:
        asr_timeout_s = (
            self._config.qwen_asr_timeout_s
            if self._config.asr_provider == "qwen"
            else finalize_timeout_seconds(capture_timeout_s=self._config.wake_word_followup_timeout_seconds)
        )
        return max(
            20.0,
            self._config.wake_word_followup_timeout_seconds + asr_timeout_s + 8.0,
        )

    def _wake_detection_suppressed(self) -> bool:
        now = monotonic()
        self._expire_stale_playback_gate(now)
        with self._playback_lock:
            playback_active = self._playback_active
            playback_suppressed_until = self._playback_suppressed_until
        return wake_detection_suppressed(
            playback_active=playback_active,
            playback_suppressed_until=playback_suppressed_until,
            noise_suppressed_until=self._noise_suppressed_until,
            now=now,
            barge_in_enabled=self._config.barge_in_enabled,
            allow_barge_in=self._config.barge_in_enabled,
        )

    def _wake_on_cooldown(self) -> bool:
        return (monotonic() - self._last_wake_at) * 1000 < self._config.wake_word_cooldown_ms

    def _reset_detectors(self) -> None:
        if self._sherpa_kws is not None:
            self._sherpa_kws.reset()

    def _read_next_voice_segment(self, stream: BinaryIO) -> bytes | None:
        prebuffer: deque[bytes] = deque(maxlen=self._wake_preroll_windows)
        current: list[bytes] = []
        voiced_windows = 0
        trailing_silence = 0
        max_segment_windows = max(
            1,
            (self._config.wake_word_window_seconds * 1000) // self._config.vad_frame_ms,
        )

        while not self._stop_event.is_set() and not self._capture_blocked():
            processed_window = self._read_processed_window(stream)
            if self._wake_detection_suppressed():
                prebuffer.clear()
                current = []
                voiced_windows = 0
                trailing_silence = 0
                continue

            is_voiced = self._voice_activity_detector.is_speech(processed_window)
            if current:
                current.append(processed_window)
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
                prebuffer.append(processed_window)
                if is_voiced:
                    current = list(prebuffer)
                    voiced_windows = 1
                    trailing_silence = 0

        return None

    def _read_processed_window(self, stream: BinaryIO) -> bytes:
        raw_window = stream.read(self._source_window_bytes)
        if len(raw_window) < self._source_window_bytes:
            raise RuntimeError("audio stream ended unexpectedly")
        converted_window = convert_pcm_to_s16_mono(
            raw_window,
            input_sample_format=self._config.audio_capture_source_sample_format,
            input_channels=self._config.audio_capture_source_channels,
            input_sample_rate_hz=self._config.audio_capture_source_sample_rate_hz,
            output_sample_rate_hz=self._config.audio_sample_rate_hz,
            channel_select=self._config.audio_capture_channel_select,
        )
        processed_window = self._audio_frontend.process_window(converted_window)
        if len(processed_window) != self._processed_window_bytes:
            raise RuntimeError(
                f"unexpected processed window size: {len(processed_window)} != {self._processed_window_bytes}"
            )
        return processed_window

    def _match_segment_for_wake(self, *, audio_path: Path, pcm_bytes: bytes) -> bool:
        if self._active_wake_word_engine == "template_kws" and self._template_kws is not None:
            detection = self._template_kws.detect_pcm(pcm_bytes)
            if detection.detected:
                self.get_logger().info(
                    "wake detected by template_kws "
                    f"score={detection.score:.3f} threshold={detection.threshold:.3f} "
                    f"template={detection.template_name or '-'}"
                )
                return True
            return False

        result = self._ensure_whisper().transcribe_file(str(audio_path), language="zh")
        match = classify_wake_text(
            result.text,
            self._config.wake_word_phrase,
            min_command_chars=self._config.wake_word_min_chars,
            aliases=self._config.wake_word_aliases,
            max_edit_distance=self._config.wake_word_max_edit_distance,
        )
        if not match.detected:
            candidate_text = result.text.strip()
            if candidate_text and looks_like_non_speech_text(candidate_text):
                self._noise_suppressed_until = max(
                    self._noise_suppressed_until,
                    monotonic() + (self._config.wake_word_noise_cooldown_ms / 1000),
                )
            elif candidate_text:
                self.get_logger().info(f"wake candidate miss: {candidate_text!r}")
            return False

        self.get_logger().info(
            f"wake detected by whisper_fallback mode={match.match_mode} phrase={match.matched_phrase!r}"
        )
        return True

    def _write_segment_wav(self, *, pcm_bytes: bytes) -> Path:
        audio_path = self._wake_dir / f"{uuid4().hex}.wav"
        write_pcm_wav(
            str(audio_path),
            pcm_bytes,
            sample_rate_hz=self._config.audio_sample_rate_hz,
            channels=self._config.audio_channels,
        )
        return audio_path

    def _publish_wake_event(self, trigger: WakeFrontendTrigger) -> None:
        # Hold off on reopening the microphone immediately so the main session
        # can claim the single ALSA capture device on Raspberry Pi hardware.
        self._handoff_blocked_until = max(
            self._handoff_blocked_until,
            monotonic() + max(1.0, self._config.wake_word_cooldown_ms / 1000),
        )
        self._wake_publisher.publish(
            String(
                data=AsrTextEnvelope(
                    session_id=trigger.session_id,
                    text="",
                    created_at_ms=now_ms(),
                    session_started_at_ms=trigger.session_started_at_ms,
                    latency_ms=trigger.latency_ms,
                    source_file=trigger.audio_path,
                    language="zh",
                    trigger=trigger.trigger,
                    wake_phrase=self._config.wake_word_phrase,
                ).to_json()
            )
        )
        self.get_logger().info(
            f"wake_event_published session_id={trigger.session_id} trigger={trigger.trigger} "
            f"audio={trigger.audio_path}"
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
