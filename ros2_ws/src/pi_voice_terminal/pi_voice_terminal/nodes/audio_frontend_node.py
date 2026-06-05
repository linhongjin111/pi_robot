from __future__ import annotations

import subprocess
import wave
from collections import deque
from pathlib import Path
from threading import Event, Lock, Thread
from time import monotonic, sleep
from typing import BinaryIO

from std_msgs.msg import String
from std_srvs.srv import Trigger

from ._ros import Node, rclpy, require_rclpy
from ..core.audio import (
    alsa_sample_width_bytes,
    build_arecord_stream_command,
    convert_pcm_to_s16_mono,
    write_pcm_wav,
)
from ..core.audio_frontend import AudioFrontendProcessor
from ..core.clients import QwenAsrClient, WhisperHttpClient
from ..core.config import EndpointConfig
from ..core.envelopes import (
    AsrTextEnvelope,
    AudioCaptureEnvelope,
    AudioSegmentEnvelope,
    CaptureRequestEnvelope,
    PlaybackStateEnvelope,
    TtsRequestEnvelope,
    now_ms,
)
from ..core.live_asr import StreamingAsrSession, finalize_timeout_seconds
from ..core.topics import (
    ASSISTANT_ASR_TEXT_TOPIC,
    ASSISTANT_AUDIO_CAPTURE_TOPIC,
    ASSISTANT_AUDIO_SEGMENT_TOPIC,
    ASSISTANT_CAPTURE_REQUEST_TOPIC,
    ASSISTANT_INTERRUPT_PLAYBACK_SERVICE,
    ASSISTANT_PLAYBACK_STATE_TOPIC,
    ASSISTANT_TTS_TEXT_TOPIC,
)
from ..core.vad import VadFactoryConfig, build_voice_activity_detector


class AudioFrontendNode(Node):
    def __init__(self) -> None:
        super().__init__("audio_frontend_node")
        self._config = EndpointConfig.from_env()
        self._whisper = WhisperHttpClient(self._config.whisper_base_url)
        self._qwen_asr = (
            QwenAsrClient(
                self._config.qwen_asr_base_url,
                api_key=self._config.qwen_asr_api_key or "",
                model=self._config.qwen_asr_model,
                timeout_s=self._config.qwen_asr_timeout_s,
                prompt=self._config.qwen_asr_prompt,
            )
            if self._config.asr_provider == "qwen"
            else None
        )

        self._audio_capture_publisher = self.create_publisher(String, ASSISTANT_AUDIO_CAPTURE_TOPIC, 10)
        self._audio_segment_publisher = self.create_publisher(String, ASSISTANT_AUDIO_SEGMENT_TOPIC, 10)
        self._asr_publisher = self.create_publisher(String, ASSISTANT_ASR_TEXT_TOPIC, 10)
        self._tts_request_publisher = self.create_publisher(String, ASSISTANT_TTS_TEXT_TOPIC, 10)
        self._capture_subscription = self.create_subscription(
            String,
            ASSISTANT_CAPTURE_REQUEST_TOPIC,
            self._handle_capture_request,
            10,
        )
        self._playback_subscription = self.create_subscription(
            String,
            ASSISTANT_PLAYBACK_STATE_TOPIC,
            self._handle_playback_state,
            10,
        )
        self._interrupt_playback_client = self.create_client(
            Trigger,
            ASSISTANT_INTERRUPT_PLAYBACK_SERVICE,
        )

        self._base_log_dir = Path(self._config.assistant_log_dir)
        self._raw_dir = self._base_log_dir / "audio" / "raw"
        self._segment_dir = self._base_log_dir / "audio" / "segments"
        for directory in (self._raw_dir, self._segment_dir):
            directory.mkdir(parents=True, exist_ok=True)

        self._session_lock = Lock()
        self._stop_event = Event()
        self._session_thread: Thread | None = None
        self._playback_waiters: dict[str, Event] = {}
        self._playback_waiters_lock = Lock()
        self._source_window_bytes = self._compute_source_window_bytes()
        self._processed_window_bytes = self._compute_processed_window_bytes()
        self._preroll_windows = max(0, self._config.vad_preroll_ms // self._config.vad_frame_ms)
        self._trailing_silence_windows = max(
            1,
            self._config.wake_word_trailing_silence_ms // self._config.vad_frame_ms,
        )
        self._min_voiced_windows = max(
            1,
            (self._config.vad_min_voice_ms + self._config.vad_frame_ms - 1)
            // self._config.vad_frame_ms,
        )
        self._min_voice_ratio = max(0.0, min(1.0, self._config.vad_min_voice_ratio))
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
        self.get_logger().info(
            "audio_frontend_node started; "
            f"asr_provider={self._config.asr_provider} "
            f"whisper={self._config.whisper_base_url} "
            f"vad_engine={self._active_vad_engine} "
            f"min_voice_ms={self._config.vad_min_voice_ms}"
        )

    def destroy_node(self) -> bool:
        self._stop_event.set()
        if self._session_thread and self._session_thread.is_alive():
            self._session_thread.join(timeout=3.0)
        return super().destroy_node()

    def _handle_capture_request(self, msg: String) -> None:
        request = CaptureRequestEnvelope.from_json(msg.data)
        if not self._session_lock.acquire(blocking=False):
            self.get_logger().info(
                f"capture request ignored because frontend is busy session_id={request.session_id}"
            )
            return

        self._session_thread = Thread(
            target=self._run_capture_request,
            name=f"audio-frontend-{request.session_id[:8]}",
            kwargs={"request": request},
            daemon=True,
        )
        self._session_thread.start()

    def _run_capture_request(self, *, request: CaptureRequestEnvelope) -> None:
        try:
            if request.interrupt_playback:
                self._interrupt_playback()

            if request.wake_ack_text:
                self._play_wake_ack_and_wait(request)

            prebuffer_pcm = self._load_wake_seed_pcm(request.prebuffer_source_file or "")
            capture_timeout_s = (
                self._config.continuous_followup_timeout_seconds
                if request.trigger == "continuous_followup"
                else
                self._config.wake_word_followup_timeout_seconds
                if "wake_word" in request.trigger
                else self._config.audio_capture_seconds
            )
            audio_path, duration_ms, result_text, result_language, error = self._capture_live_audio_with_asr(
                session_id=request.session_id,
                trigger=request.trigger,
                language=request.language,
                timeout_s=capture_timeout_s,
                max_segment_duration_s=capture_timeout_s,
                prebuffer_pcm=prebuffer_pcm,
            )
            self._publish_audio_capture(
                session_id=request.session_id,
                file_path=str(audio_path),
                session_started_at_ms=request.session_started_at_ms,
                duration_ms=duration_ms,
                conversation_id=request.conversation_id,
                turn_index=request.turn_index,
            )
            self._publish_audio_segment(
                session_id=request.session_id,
                file_path=str(audio_path),
                session_started_at_ms=request.session_started_at_ms,
                conversation_id=request.conversation_id,
                turn_index=request.turn_index,
            )
            self._publish_asr_text(
                session_id=request.session_id,
                session_started_at_ms=request.session_started_at_ms,
                text=result_text,
                source_file=str(audio_path),
                latency_ms=duration_ms,
                language=result_language,
                trigger=request.trigger,
                error=error,
                conversation_id=request.conversation_id,
                turn_index=request.turn_index,
            )
        except Exception as exc:
            self.get_logger().error(
                f"audio frontend capture failed for {request.session_id}: {exc}"
            )
            self._publish_asr_text(
                session_id=request.session_id,
                session_started_at_ms=request.session_started_at_ms,
                text="",
                source_file="",
                latency_ms=0,
                language=request.language,
                trigger=request.trigger,
                error=str(exc),
                conversation_id=request.conversation_id,
                turn_index=request.turn_index,
            )
        finally:
            self._session_lock.release()

    def _handle_playback_state(self, msg: String) -> None:
        envelope = PlaybackStateEnvelope.from_json(msg.data)
        if envelope.state not in {"completed", "failed", "interrupted"}:
            return
        with self._playback_waiters_lock:
            waiter = self._playback_waiters.get(envelope.session_id)
        if waiter is not None:
            waiter.set()

    def _play_wake_ack_and_wait(self, request: CaptureRequestEnvelope) -> None:
        spoken_text = request.wake_ack_text or ""
        if not spoken_text.strip():
            return

        waiter = Event()
        with self._playback_waiters_lock:
            self._playback_waiters[request.session_id] = waiter
        try:
            self._tts_request_publisher.publish(
                String(
                    data=TtsRequestEnvelope(
                        session_id=request.session_id,
                        text=spoken_text,
                        created_at_ms=now_ms(),
                        session_started_at_ms=request.session_started_at_ms,
                        is_final_chunk=True,
                        audio_path=self._config.wake_word_ack_audio_path or None,
                        conversation_id=request.conversation_id,
                        turn_index=request.turn_index,
                    ).to_json()
                )
            )
            if not waiter.wait(timeout=self._wake_ack_playback_timeout_s(spoken_text)):
                self.get_logger().warning(
                    f"wake acknowledgement playback wait timed out session_id={request.session_id}"
                )
            sleep(0.25)
        finally:
            with self._playback_waiters_lock:
                current = self._playback_waiters.get(request.session_id)
                if current is waiter:
                    self._playback_waiters.pop(request.session_id, None)

    def _wake_ack_playback_timeout_s(self, spoken_text: str) -> float:
        audio_path = self._config.wake_word_ack_audio_path
        if audio_path:
            try:
                with wave.open(str(Path(audio_path)), "rb") as reader:
                    frames = max(0, reader.getnframes())
                    rate = max(1, reader.getframerate())
                    return min(8.0, max(2.0, (frames / rate) + 1.5))
            except Exception:
                pass
        return min(8.0, max(2.5, len(spoken_text) * 0.45 + 1.5))

    def _interrupt_playback(self) -> None:
        if not self._interrupt_playback_client.wait_for_service(timeout_sec=0.2):
            return
        future = self._interrupt_playback_client.call_async(Trigger.Request())
        deadline = monotonic() + 1.0
        while monotonic() < deadline and not future.done():
            sleep(0.02)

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

    def _read_next_voice_segment_streaming(
        self,
        stream: BinaryIO,
        *,
        timeout_s: float | None,
        max_segment_duration_s: int | None,
        on_window,
        seed_windows: list[bytes] | None = None,
    ) -> bytes | None:
        deadline = monotonic() + timeout_s if timeout_s is not None else None
        prebuffer: deque[bytes] = deque(maxlen=self._preroll_windows)
        current: list[bytes] = []
        voiced_windows = 0
        trailing_silence = 0
        max_segment_windows = max(
            1,
            ((max_segment_duration_s or self._config.audio_capture_seconds) * 1000)
            // self._config.vad_frame_ms,
        )

        if seed_windows:
            current = list(seed_windows)
            for seed_window in current:
                on_window(seed_window)
                if self._voice_activity_detector.is_speech(seed_window):
                    voiced_windows += 1
            if current and voiced_windows == 0:
                voiced_windows = 1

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
            processed_window = self._audio_frontend.process_window(converted_window)
            is_voiced = self._voice_activity_detector.is_speech(processed_window)
            if current:
                current.append(processed_window)
                on_window(processed_window)
                if is_voiced:
                    voiced_windows += 1
                    trailing_silence = 0
                else:
                    trailing_silence += 1

                if len(current) >= max_segment_windows:
                    if self._voice_segment_is_acceptable(
                        voiced_windows=voiced_windows,
                        total_windows=len(current),
                    ):
                        return b"".join(current)
                    current = []
                    prebuffer.clear()
                    voiced_windows = 0
                    trailing_silence = 0
                    continue

                if trailing_silence > self._trailing_silence_windows:
                    keep_count = max(
                        0,
                        len(current) - (trailing_silence - self._trailing_silence_windows),
                    )
                    if not self._voice_segment_is_acceptable(
                        voiced_windows=voiced_windows,
                        total_windows=keep_count,
                    ):
                        current = []
                        prebuffer.clear()
                        voiced_windows = 0
                        trailing_silence = 0
                        continue
                    return b"".join(current[:keep_count])
            else:
                prebuffer.append(processed_window)
                if is_voiced:
                    current = list(prebuffer)
                    for buffered_window in current:
                        on_window(buffered_window)
                    voiced_windows = 1
                    trailing_silence = 0

        return None

    def _voice_segment_is_acceptable(self, *, voiced_windows: int, total_windows: int) -> bool:
        if voiced_windows < self._min_voiced_windows:
            return False
        if total_windows <= 0:
            return False
        return (voiced_windows / total_windows) >= self._min_voice_ratio

    def _capture_live_audio_with_asr(
        self,
        *,
        session_id: str,
        trigger: str,
        language: str,
        timeout_s: float | None,
        max_segment_duration_s: int | None,
        prebuffer_pcm: bytes | None = None,
    ) -> tuple[Path, int, str, str | None, str | None]:
        if self._config.asr_provider == "qwen":
            return self._capture_live_audio_with_qwen_asr(
                session_id=session_id,
                trigger=trigger,
                language=language,
                timeout_s=timeout_s,
                max_segment_duration_s=max_segment_duration_s,
                prebuffer_pcm=prebuffer_pcm,
            )

        process: subprocess.Popen[bytes] | None = None
        started = monotonic()
        result_text = ""
        partial_text = ""
        result_language = None if language == "auto" else language
        stream_session: StreamingAsrSession | None = None
        seed_windows = self._split_processed_pcm(prebuffer_pcm or b"")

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
        stream = process.stdout

        try:
            if stream is None:
                raise RuntimeError("audio capture stream stdout unavailable")

            stream_session = StreamingAsrSession(
                whisper=self._whisper,
                language=language,
                sample_rate_hz=self._config.audio_sample_rate_hz,
                channels=self._config.audio_channels,
                require_streaming=self._config.asr_require_streaming,
            )
            stream_session.open()

            def on_window(window: bytes) -> None:
                nonlocal partial_text, result_text, result_language
                if stream_session is None:
                    return
                stream_session.send_audio(window)
                current = stream_session.poll(timeout_s=0.0)
                if current.language:
                    result_language = current.language
                if current.partial_text and current.partial_text != partial_text:
                    partial_text = current.partial_text
                if current.text:
                    result_text = current.text

            pcm_bytes = self._read_next_voice_segment_streaming(
                stream,
                timeout_s=timeout_s,
                max_segment_duration_s=max_segment_duration_s,
                on_window=on_window,
                seed_windows=seed_windows,
            )
            if not pcm_bytes:
                raise TimeoutError("no speech captured before timeout")

            target_directory = self._segment_dir if "wake_word" in trigger else self._raw_dir
            output_path = target_directory / f"{session_id}.wav"
            write_pcm_wav(
                str(output_path),
                pcm_bytes,
                sample_rate_hz=self._config.audio_sample_rate_hz,
                channels=self._config.audio_channels,
            )

            finalized = stream_session.finish(
                timeout_s=finalize_timeout_seconds(
                    audio_seconds=(
                        len(pcm_bytes)
                        / (self._config.audio_sample_rate_hz * self._config.audio_channels * 2)
                    ),
                    capture_timeout_s=timeout_s,
                )
            )
            if finalized.language:
                result_language = finalized.language
            if finalized.partial_text and finalized.partial_text != partial_text:
                partial_text = finalized.partial_text
            if finalized.text:
                result_text = finalized.text

            if result_text.strip():
                return (
                    output_path,
                    int((monotonic() - started) * 1000),
                    result_text.strip(),
                    result_language,
                    finalized.error or None,
                )

            raise RuntimeError("streaming ASR completed without final or partial text")
        finally:
            if stream_session is not None:
                stream_session.close()
            if process is not None:
                process.terminate()
                try:
                    process.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    process.kill()
                process.wait(timeout=1.0)

    def _capture_live_audio_with_qwen_asr(
        self,
        *,
        session_id: str,
        trigger: str,
        language: str,
        timeout_s: float | None,
        max_segment_duration_s: int | None,
        prebuffer_pcm: bytes | None = None,
    ) -> tuple[Path, int, str, str | None, str | None]:
        if self._qwen_asr is None:
            raise RuntimeError("qwen asr provider is selected but client is not initialized")

        process: subprocess.Popen[bytes] | None = None
        started = monotonic()
        seed_windows = self._split_processed_pcm(prebuffer_pcm or b"")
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
                raise RuntimeError("audio capture stream stdout unavailable")

            pcm_bytes = self._read_next_voice_segment_streaming(
                process.stdout,
                timeout_s=timeout_s,
                max_segment_duration_s=max_segment_duration_s,
                on_window=lambda _window: None,
                seed_windows=seed_windows,
            )
            if not pcm_bytes:
                raise TimeoutError("no speech captured before timeout")

            target_directory = self._segment_dir if "wake_word" in trigger else self._raw_dir
            output_path = target_directory / f"{session_id}.wav"
            write_pcm_wav(
                str(output_path),
                pcm_bytes,
                sample_rate_hz=self._config.audio_sample_rate_hz,
                channels=self._config.audio_channels,
            )

            transcription = self._qwen_asr.transcribe_file(str(output_path), language=language)
            if not transcription.text.strip():
                raise RuntimeError("qwen ASR completed without text")
            return (
                output_path,
                int((monotonic() - started) * 1000),
                transcription.text.strip(),
                transcription.language,
                None,
            )
        finally:
            if process is not None:
                process.terminate()
                try:
                    process.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=1.0)

    def _split_processed_pcm(self, pcm_bytes: bytes) -> list[bytes]:
        if not pcm_bytes:
            return []
        window_size = self._processed_window_bytes
        usable_bytes = len(pcm_bytes) - (len(pcm_bytes) % window_size)
        if usable_bytes <= 0:
            return []
        return [
            pcm_bytes[index : index + window_size]
            for index in range(0, usable_bytes, window_size)
        ]

    def _load_wake_seed_pcm(self, source_file: str) -> bytes:
        if not source_file:
            return b""
        path = Path(source_file)
        if not path.exists():
            return b""
        try:
            with wave.open(str(path), "rb") as reader:
                if reader.getsampwidth() != 2:
                    return b""
                pcm_bytes = reader.readframes(reader.getnframes())
        except Exception:
            return b""

        seed_ms = max(
            self._config.vad_frame_ms,
            self._config.wake_word_preroll_ms + self._config.wake_word_handoff_ms,
        )
        keep_bytes = int(
            self._config.audio_sample_rate_hz
            * self._config.audio_channels
            * 2
            * seed_ms
            / 1000
        )
        keep_bytes = max(self._processed_window_bytes, keep_bytes)
        keep_bytes -= keep_bytes % self._processed_window_bytes
        if keep_bytes <= 0:
            return b""
        return pcm_bytes[-keep_bytes:]

    def _publish_audio_capture(
        self,
        *,
        session_id: str,
        file_path: str,
        session_started_at_ms: int,
        duration_ms: int,
        conversation_id: str | None,
        turn_index: int,
    ) -> None:
        self._audio_capture_publisher.publish(
            String(
                data=AudioCaptureEnvelope(
                    session_id=session_id,
                    file_path=file_path,
                    created_at_ms=now_ms(),
                    session_started_at_ms=session_started_at_ms,
                    duration_ms=duration_ms,
                    sample_rate_hz=self._config.audio_sample_rate_hz,
                    channels=self._config.audio_channels,
                    conversation_id=conversation_id,
                    turn_index=turn_index,
                ).to_json()
            )
        )

    def _publish_audio_segment(
        self,
        *,
        session_id: str,
        file_path: str,
        session_started_at_ms: int,
        conversation_id: str | None,
        turn_index: int,
    ) -> None:
        self._audio_segment_publisher.publish(
            String(
                data=AudioSegmentEnvelope(
                    session_id=session_id,
                    file_path=file_path,
                    created_at_ms=now_ms(),
                    session_started_at_ms=session_started_at_ms,
                    language="auto",
                    sample_rate_hz=self._config.audio_sample_rate_hz,
                    conversation_id=conversation_id,
                    turn_index=turn_index,
                ).to_json()
            )
        )

    def _publish_asr_text(
        self,
        *,
        session_id: str,
        session_started_at_ms: int,
        text: str,
        source_file: str,
        latency_ms: int,
        language: str | None,
        trigger: str,
        error: str | None = None,
        conversation_id: str | None = None,
        turn_index: int = 1,
    ) -> None:
        self._asr_publisher.publish(
            String(
                data=AsrTextEnvelope(
                    session_id=session_id,
                    text=text,
                    created_at_ms=now_ms(),
                    session_started_at_ms=session_started_at_ms,
                    latency_ms=latency_ms,
                    source_file=source_file,
                    language=language,
                    error=error,
                    trigger=trigger,
                    wake_phrase=self._config.wake_word_phrase if "wake_word" in trigger else None,
                    conversation_id=conversation_id,
                    turn_index=turn_index,
                ).to_json()
            )
        )


def main(args: list[str] | None = None) -> None:
    require_rclpy()
    rclpy.init(args=args)
    node = AudioFrontendNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()
