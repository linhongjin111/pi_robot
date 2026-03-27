from __future__ import annotations

import json
import shutil
import subprocess
from collections import deque
from pathlib import Path
from queue import Queue
from threading import Event, Lock, Thread
from time import monotonic, sleep
from typing import BinaryIO
from uuid import uuid4

from std_msgs.msg import String
from std_srvs.srv import Trigger

from ._ros import Node, rclpy, require_rclpy
from ..core.audio import (
    alsa_sample_width_bytes,
    build_arecord_command,
    build_arecord_raw_capture_command,
    build_arecord_stream_command,
    convert_pcm_to_s16_mono,
    trim_wav_file,
    write_pcm_wav,
)
from ..core.audio_frontend import AudioFrontendProcessor
from ..core.clients import (
    OpenClawGatewayClient,
    PiperHttpClient,
    WhisperHttpClient,
    build_openclaw_chat_request,
    sanitize_spoken_reply_text,
)
from ..core.config import EndpointConfig
from ..core.contracts import DialogReply, SkillAction
from ..core.envelopes import (
    ActionResultEnvelope,
    AsrTextEnvelope,
    AssistantStateEnvelope,
    AudioCaptureEnvelope,
    AudioSegmentEnvelope,
    DialogReplyEnvelope,
    PlaybackStateEnvelope,
    TtsRequestEnvelope,
    now_ms,
)
from ..core.kws import TemplateWakeWordEngine, bootstrap_wake_word_templates
from ..core.live_asr import StreamingAsrSession, finalize_timeout_seconds
from ..core.mcp import DeviceMcpServer
from ..core.playback_control import apply_playback_state, wake_detection_suppressed
from ..core.skills import LocalActionExecutor
from ..core.streaming import ReplyTextChunker
from ..core.vad import VadFactoryConfig, build_voice_activity_detector
from ..core.state_machine import (
    AssistantState,
    InvalidTransitionError,
    SessionEvent,
    SessionEventType,
    SessionStateMachine,
    TransitionResult,
)
from ..core.topics import (
    ASSISTANT_ACTION_RESULT_TOPIC,
    ASSISTANT_ASR_TEXT_TOPIC,
    ASSISTANT_AUDIO_CAPTURE_TOPIC,
    ASSISTANT_AUDIO_SEGMENT_TOPIC,
    ASSISTANT_CAPTURE_AUDIO_SERVICE,
    ASSISTANT_DIALOG_REPLY_TOPIC,
    ASSISTANT_INTERRUPT_PLAYBACK_SERVICE,
    ASSISTANT_MCP_REQUEST_TOPIC,
    ASSISTANT_MCP_RESPONSE_TOPIC,
    ASSISTANT_PLAYBACK_STATE_TOPIC,
    ASSISTANT_QUERY_STATUS_SERVICE,
    ASSISTANT_STATE_TOPIC,
    ASSISTANT_TTS_TEXT_TOPIC,
    ASSISTANT_WAKE_EVENT_TOPIC,
)
from ..core.wake_word import WakeWordMatch, classify_wake_text, looks_like_non_speech_text


class VoiceTerminalNode(Node):
    def __init__(self) -> None:
        super().__init__("voice_terminal_node")
        self._config = EndpointConfig.from_env()
        self._state_machine = SessionStateMachine()
        self._executor = LocalActionExecutor(
            volume_control_name=self._config.volume_control_name,
            led_red_gpio_pin=self._config.led_red_gpio_pin,
            led_green_gpio_pin=self._config.led_green_gpio_pin,
            led_blue_gpio_pin=self._config.led_blue_gpio_pin,
            led_default_color=self._config.led_default_color,
            led_active_high=self._config.led_active_high,
        )
        self._mcp_server = DeviceMcpServer(
            self._executor,
            server_name=self._config.assistant_device_name,
            server_version=self._config.assistant_device_version,
        )
        self._whisper = WhisperHttpClient(self._config.whisper_base_url)
        self._openclaw = OpenClawGatewayClient(
            self._config.openclaw_ws_url,
            token=self._config.openclaw_token,
            state_dir=self._config.openclaw_client_state_dir,
            idle_after_content_ms=self._config.openclaw_idle_after_content_ms,
            client_version=self._config.assistant_device_version,
        )
        self._piper = PiperHttpClient(self._config.piper_base_url)

        self._audio_capture_publisher = self.create_publisher(String, ASSISTANT_AUDIO_CAPTURE_TOPIC, 10)
        self._audio_segment_publisher = self.create_publisher(String, ASSISTANT_AUDIO_SEGMENT_TOPIC, 10)
        self._wake_publisher = self.create_publisher(String, ASSISTANT_WAKE_EVENT_TOPIC, 10)
        self._asr_publisher = self.create_publisher(String, ASSISTANT_ASR_TEXT_TOPIC, 10)
        self._dialog_publisher = self.create_publisher(String, ASSISTANT_DIALOG_REPLY_TOPIC, 10)
        self._tts_request_publisher = self.create_publisher(String, ASSISTANT_TTS_TEXT_TOPIC, 10)
        self._action_result_publisher = self.create_publisher(String, ASSISTANT_ACTION_RESULT_TOPIC, 10)
        self._playback_publisher = self.create_publisher(String, ASSISTANT_PLAYBACK_STATE_TOPIC, 10)
        self._state_publisher = self.create_publisher(String, ASSISTANT_STATE_TOPIC, 10)
        self._mcp_response_publisher = self.create_publisher(String, ASSISTANT_MCP_RESPONSE_TOPIC, 10)

        self._capture_service = self.create_service(
            Trigger,
            ASSISTANT_CAPTURE_AUDIO_SERVICE,
            self._handle_capture_audio,
        )
        self._interrupt_service = self.create_service(
            Trigger,
            ASSISTANT_INTERRUPT_PLAYBACK_SERVICE,
            self._handle_interrupt_playback,
        )
        self._query_service = self.create_service(
            Trigger,
            ASSISTANT_QUERY_STATUS_SERVICE,
            self._handle_query_status,
        )
        self._mcp_request_subscription = self.create_subscription(
            String,
            ASSISTANT_MCP_REQUEST_TOPIC,
            self._handle_mcp_request,
            10,
        )

        self._base_log_dir = Path(self._config.assistant_log_dir)
        self._raw_dir = self._base_log_dir / "audio" / "raw"
        self._segment_dir = self._base_log_dir / "audio" / "segments"
        self._wake_dir = self._base_log_dir / "wake_word"
        self._wake_template_dir = Path(
            self._config.wake_word_template_dir or (self._base_log_dir / "wake_word_templates")
        )
        self._tts_dir = self._base_log_dir / "tts"
        for directory in (
            self._raw_dir,
            self._segment_dir,
            self._wake_dir,
            self._wake_template_dir,
            self._tts_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)

        self._session_lock = Lock()
        self._playback_lock = Lock()
        self._playback_process: subprocess.Popen[bytes] | None = None
        self._playback_interrupted = Event()
        self._stop_event = Event()
        self._wake_pause_requested = Event()
        self._wake_paused = Event()
        self._session_thread: Thread | None = None
        self._wake_thread: Thread | None = None

        self._last_wake_at = 0.0
        self._playback_active = False
        self._playback_suppressed_until = 0.0
        self._noise_suppressed_until = 0.0
        self._source_window_bytes = self._compute_source_window_bytes()
        self._preroll_windows = max(0, self._config.vad_preroll_ms // self._config.vad_frame_ms)
        self._trailing_silence_windows = max(
            1,
            self._config.wake_word_trailing_silence_ms // self._config.vad_frame_ms,
        )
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
        self._wake_word_detector: TemplateWakeWordEngine | None = None
        self._active_wake_word_engine = self._initialize_wake_word_engine()

        if self._config.wake_word_enabled:
            self._wake_thread = Thread(
                target=self._run_wake_word_loop,
                name="voice-terminal-wake",
                daemon=True,
            )
            self._wake_thread.start()

        self.get_logger().info(
            "voice_terminal_node started; "
            f"runtime_mode={self._config.assistant_runtime_mode} "
            f"device_name={self._config.assistant_device_name} "
            f"wake_word_enabled={self._config.wake_word_enabled} "
            f"wake_engine={self._active_wake_word_engine} "
            f"vad_engine={self._active_vad_engine} "
            f"barge_in={self._config.barge_in_enabled} "
            f"openclaw={self._config.openclaw_ws_url} "
            f"whisper={self._config.whisper_base_url} "
            f"piper={self._config.piper_base_url}"
        )

    def destroy_node(self) -> bool:
        self._stop_event.set()
        self._wake_pause_requested.set()
        self._interrupt_playback_process()
        if self._wake_thread and self._wake_thread.is_alive():
            self._wake_thread.join(timeout=3.0)
        if self._session_thread and self._session_thread.is_alive():
            self._session_thread.join(timeout=3.0)
        self._executor.close()
        return super().destroy_node()

    def _handle_capture_audio(
        self, request: Trigger.Request, response: Trigger.Response
    ) -> Trigger.Response:
        del request
        if not self._session_lock.acquire(blocking=False):
            response.success = False
            response.message = "assistant busy"
            return response

        session_id = uuid4().hex
        session_started_at_ms = now_ms()
        try:
            self._dispatch_state(SessionEventType.START_LISTENING, session_id=session_id)
            self._start_session_thread(
                target=self._run_live_audio_session,
                name=f"session-{session_id[:8]}",
                kwargs={
                    "session_id": session_id,
                    "session_started_at_ms": session_started_at_ms,
                    "trigger": "manual_capture",
                    "language": "auto",
                    "pause_wake_listener": True,
                },
            )
            response.success = True
            response.message = session_id
            return response
        except Exception as exc:
            self.get_logger().error(f"manual capture failed: {exc}")
            self._reset_if_needed()
            self._release_session_lock()
            response.success = False
            response.message = str(exc)
            return response

    def _handle_interrupt_playback(
        self, request: Trigger.Request, response: Trigger.Response
    ) -> Trigger.Response:
        del request
        interrupted = self._interrupt_playback_process()
        if interrupted:
            active_session_id = self._state_machine.session_id
            if active_session_id:
                self._dispatch_state(SessionEventType.INTERRUPT, session_id=active_session_id)
                self._publish_playback_state(
                    session_id=active_session_id,
                    session_started_at_ms=now_ms(),
                    state="interrupted",
                    latency_ms=0,
                )
        response.success = interrupted
        response.message = "playback interrupted" if interrupted else "no playback process"
        return response

    def _handle_query_status(
        self, request: Trigger.Request, response: Trigger.Response
    ) -> Trigger.Response:
        del request
        device_status_payload: dict[str, object]
        try:
            device_status = self._mcp_server.call_tool("self.get_device_status", {})
            device_status_payload = json.loads(device_status.text)
        except Exception as exc:
            device_status_payload = {"error": str(exc)}

        payload = {
            "assistant_state": self._state_machine.state.value,
            "session_id": self._state_machine.session_id,
            "runtime_mode": self._config.assistant_runtime_mode,
            "wake_word_enabled": self._config.wake_word_enabled,
            "wake_word_engine": self._active_wake_word_engine,
            "vad_engine": self._active_vad_engine,
            "barge_in_enabled": self._config.barge_in_enabled,
            "playback_active": self._playback_active,
            "session_busy": self._session_lock.locked(),
            "device": device_status_payload,
        }
        response.success = True
        response.message = json.dumps(payload, ensure_ascii=False)
        return response

    def _initialize_wake_word_engine(self) -> str:
        requested = (self._config.assistant_wake_word_engine or "auto").strip().lower() or "auto"
        if requested not in {"auto", "template_kws", "whisper_fallback"}:
            requested = "auto"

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
                    bootstrapped = bootstrap_wake_word_templates(
                        template_dir=str(self._wake_template_dir),
                        wake_log_dir=str(self._wake_dir),
                        whisper=self._whisper,
                        wake_phrase=self._config.wake_word_phrase,
                        wake_aliases=self._config.wake_word_aliases,
                        max_templates=self._config.wake_word_kws_bootstrap_limit,
                        min_command_chars=self._config.wake_word_min_chars,
                        max_edit_distance=self._config.wake_word_max_edit_distance,
                    )
                except Exception as exc:
                    bootstrapped = 0
                    self.get_logger().warning(f"wake template bootstrap failed: {exc}")
                if bootstrapped:
                    detector.reload()
                    self.get_logger().info(
                        f"bootstrapped {bootstrapped} wake template(s) into {self._wake_template_dir}"
                    )

            if detector.template_count > 0:
                self._wake_word_detector = detector
                return "template_kws"

            if requested == "template_kws":
                self.get_logger().warning(
                    "template_kws requested but no wake templates are available; wake detection will stay idle"
                )
                self._wake_word_detector = detector
                return "template_kws_unavailable"

        return "whisper_fallback"

    def _handle_mcp_request(self, msg: String) -> None:
        try:
            payload = json.loads(msg.data)
            if not isinstance(payload, dict):
                raise ValueError("MCP request must be a JSON object")
            response_payload = self._mcp_server.handle_jsonrpc_payload(payload)
        except Exception as exc:
            response_payload = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {
                    "code": -32700,
                    "message": str(exc),
                },
            }
        self._mcp_response_publisher.publish(
            String(data=json.dumps(response_payload, ensure_ascii=False))
        )

    def _start_session_thread(
        self,
        *,
        target,
        name: str,
        kwargs: dict[str, object],
    ) -> None:
        thread = Thread(target=target, name=name, kwargs=kwargs, daemon=True)
        self._session_thread = thread
        thread.start()

    def _run_audio_session(
        self,
        *,
        session_id: str,
        session_started_at_ms: int,
        audio_path: Path,
        trigger: str,
        language: str,
    ) -> None:
        try:
            self._publish_audio_segment(
                session_id=session_id,
                file_path=str(audio_path),
                session_started_at_ms=session_started_at_ms,
            )
            self._dispatch_state(SessionEventType.END_OF_SPEECH, session_id=session_id)
            self._dispatch_state(SessionEventType.START_ASR, session_id=session_id)

            started = monotonic()
            error: str | None = None
            result_text = ""
            result_language: str | None = language
            try:
                transcription = self._whisper.transcribe_file(str(audio_path), language=language)
                result_text = transcription.text.strip()
                result_language = transcription.language
            except Exception as exc:
                error = str(exc)
                self.get_logger().error(f"ASR failed for {audio_path}: {exc}")

            self._publish_asr_text(
                session_id=session_id,
                session_started_at_ms=session_started_at_ms,
                text=result_text,
                source_file=str(audio_path),
                latency_ms=int((monotonic() - started) * 1000),
                language=result_language,
                error=error,
                trigger=trigger,
            )
            self._run_dialog_session(
                session_id=session_id,
                session_started_at_ms=session_started_at_ms,
                input_text=result_text,
                asr_error=error,
            )
        finally:
            self._finish_session()

    def _run_live_audio_session(
        self,
        *,
        session_id: str,
        session_started_at_ms: int,
        trigger: str,
        language: str,
        pause_wake_listener: bool = False,
    ) -> None:
        wake_listener_paused = False
        try:
            if pause_wake_listener:
                wake_listener_paused = self._pause_wake_listener()
            audio_path, duration_ms, result_text, result_language, error = self._capture_live_audio_with_asr(
                session_id=session_id,
                trigger=trigger,
                language=language,
                timeout_s=self._config.audio_capture_seconds,
                max_segment_duration_s=self._config.audio_capture_seconds,
            )
            self._finalize_captured_audio_session(
                session_id=session_id,
                session_started_at_ms=session_started_at_ms,
                audio_path=audio_path,
                capture_duration_ms=duration_ms,
                input_text=result_text,
                trigger=trigger,
                language=result_language,
                asr_error=error,
            )
        except Exception as exc:
            self.get_logger().error(f"live audio session failed for {session_id}: {exc}")
            self._dispatch_state(SessionEventType.END_OF_SPEECH, session_id=session_id)
            self._dispatch_state(SessionEventType.START_ASR, session_id=session_id)
            self._publish_asr_text(
                session_id=session_id,
                session_started_at_ms=session_started_at_ms,
                text="",
                source_file="",
                latency_ms=0,
                language=language,
                trigger=trigger,
                error=str(exc),
            )
            self._run_dialog_session(
                session_id=session_id,
                session_started_at_ms=session_started_at_ms,
                input_text="",
                asr_error=str(exc),
            )
        finally:
            if wake_listener_paused:
                self._resume_wake_listener()
            self._finish_session()

    def _finalize_captured_audio_session(
        self,
        *,
        session_id: str,
        session_started_at_ms: int,
        audio_path: Path,
        capture_duration_ms: int,
        input_text: str,
        trigger: str,
        language: str | None,
        asr_error: str | None,
    ) -> None:
        self._publish_audio_capture(
            session_id=session_id,
            file_path=str(audio_path),
            session_started_at_ms=session_started_at_ms,
            duration_ms=capture_duration_ms,
        )
        self._publish_audio_segment(
            session_id=session_id,
            file_path=str(audio_path),
            session_started_at_ms=session_started_at_ms,
        )
        self._dispatch_state(SessionEventType.END_OF_SPEECH, session_id=session_id)
        self._dispatch_state(SessionEventType.START_ASR, session_id=session_id)
        self._publish_asr_text(
            session_id=session_id,
            session_started_at_ms=session_started_at_ms,
            text=input_text,
            source_file=str(audio_path),
            latency_ms=capture_duration_ms,
            language=language,
            trigger=trigger,
            error=asr_error,
        )
        self._run_dialog_session(
            session_id=session_id,
            session_started_at_ms=session_started_at_ms,
            input_text=input_text,
            asr_error=asr_error,
        )

    def _run_finalize_captured_audio_session(
        self,
        *,
        session_id: str,
        session_started_at_ms: int,
        audio_path: Path,
        capture_duration_ms: int,
        input_text: str,
        trigger: str,
        language: str | None,
        asr_error: str | None,
    ) -> None:
        try:
            self._finalize_captured_audio_session(
                session_id=session_id,
                session_started_at_ms=session_started_at_ms,
                audio_path=audio_path,
                capture_duration_ms=capture_duration_ms,
                input_text=input_text,
                trigger=trigger,
                language=language,
                asr_error=asr_error,
            )
        finally:
            self._finish_session()

    def _run_text_session(
        self,
        *,
        session_id: str,
        session_started_at_ms: int,
        source_file: str,
        input_text: str,
        trigger: str,
        latency_ms: int,
        language: str | None,
    ) -> None:
        try:
            self._publish_audio_segment(
                session_id=session_id,
                file_path=source_file,
                session_started_at_ms=session_started_at_ms,
            )
            self._dispatch_state(SessionEventType.END_OF_SPEECH, session_id=session_id)
            self._dispatch_state(SessionEventType.START_ASR, session_id=session_id)
            self._publish_asr_text(
                session_id=session_id,
                session_started_at_ms=session_started_at_ms,
                text=input_text,
                source_file=source_file,
                latency_ms=latency_ms,
                language=language,
                trigger=trigger,
            )
            self._run_dialog_session(
                session_id=session_id,
                session_started_at_ms=session_started_at_ms,
                input_text=input_text,
                asr_error=None,
            )
        finally:
            self._finish_session()

    def _run_dialog_session(
        self,
        *,
        session_id: str,
        session_started_at_ms: int,
        input_text: str,
        asr_error: str | None,
    ) -> None:
        self._dispatch_state(SessionEventType.ASR_COMPLETE, session_id=session_id)
        clean_text = input_text.strip()

        if not clean_text:
            envelope = DialogReplyEnvelope(
                session_id=session_id,
                reply_text="没听清，请再说一遍。",
                created_at_ms=now_ms(),
                session_started_at_ms=session_started_at_ms,
                latency_ms=0,
                error=asr_error or "empty transcription",
            )
            self._publish_dialog_reply(envelope)
            self._dispatch_state(
                SessionEventType.DIALOG_READY,
                session_id=session_id,
                payload=envelope.to_dialog_reply(),
            )
            self._speak_text(
                session_id=session_id,
                session_started_at_ms=session_started_at_ms,
                text=envelope.reply_text,
            )
            return

        gateway_request = build_openclaw_chat_request(clean_text)
        if gateway_request.message == clean_text:
            self._run_streaming_dialog_session(
                session_id=session_id,
                session_started_at_ms=session_started_at_ms,
                clean_text=clean_text,
                gateway_request=gateway_request,
            )
            return

        self._run_structured_dialog_session(
            session_id=session_id,
            session_started_at_ms=session_started_at_ms,
            clean_text=clean_text,
            gateway_request=gateway_request,
        )

    def _run_streaming_dialog_session(
        self,
        *,
        session_id: str,
        session_started_at_ms: int,
        clean_text: str,
        gateway_request,
    ) -> None:
        started = monotonic()
        playback_queue, playback_thread, playback_state = self._start_reply_player(
            session_id=session_id,
            session_started_at_ms=session_started_at_ms,
        )
        chunker = ReplyTextChunker()
        speaking_started = False
        final_envelope: DialogReplyEnvelope | None = None
        final_reply_text = ""

        try:
            for event in self._openclaw.stream_chat(
                session_key=f"assistant:{session_id}",
                message=gateway_request.message or clean_text,
                timeout_ms=self._config.openclaw_chat_timeout_ms,
                idle_after_content_ms=gateway_request.idle_after_content_ms,
            ):
                if event.kind == "assistant_text":
                    final_reply_text = event.text
                    for chunk in chunker.push(event.delta):
                        if not speaking_started:
                            self._dispatch_state(
                                SessionEventType.DIALOG_READY,
                                session_id=session_id,
                                payload=DialogReply(
                                    reply_text=chunk,
                                    session_id=session_id,
                                ),
                            )
                            speaking_started = True
                        playback_queue.put(chunk)
                elif event.kind == "final" and event.result is not None:
                    spoken_reply = sanitize_spoken_reply_text(event.result.reply_text) or "好的。"
                    final_envelope = DialogReplyEnvelope(
                        session_id=session_id,
                        reply_text=spoken_reply,
                        created_at_ms=now_ms(),
                        session_started_at_ms=session_started_at_ms,
                        latency_ms=int((monotonic() - started) * 1000),
                        actions=[
                            {"name": action.name, "arguments": action.arguments}
                            for action in event.result.actions
                        ],
                        run_id=event.result.run_id,
                    )
                    final_reply_text = spoken_reply or final_reply_text

            if final_envelope is None:
                raise RuntimeError("OpenClaw stream ended without final result")

            trailing_chunk = chunker.flush()
            if trailing_chunk:
                if not speaking_started:
                    self._dispatch_state(
                        SessionEventType.DIALOG_READY,
                        session_id=session_id,
                        payload=DialogReply(
                            reply_text=trailing_chunk,
                            session_id=session_id,
                        ),
                    )
                    speaking_started = True
                playback_queue.put(trailing_chunk)

            if not speaking_started:
                fallback_chunk = final_envelope.reply_text or final_reply_text or "好的。"
                self._dispatch_state(
                    SessionEventType.DIALOG_READY,
                    session_id=session_id,
                    payload=DialogReply(
                        reply_text=fallback_chunk,
                        session_id=session_id,
                    ),
                )
                playback_queue.put(fallback_chunk)

            self._publish_dialog_reply(final_envelope)
            playback_queue.put(None)
            playback_thread.join()
            playback_error = playback_state.get("error")
            if playback_error:
                raise RuntimeError(str(playback_error))
            self._publish_playback_state(
                session_id=session_id,
                session_started_at_ms=session_started_at_ms,
                state="completed",
                latency_ms=int((monotonic() - started) * 1000),
            )
            self._dispatch_state(SessionEventType.PLAYBACK_COMPLETE, session_id=session_id)
        except Exception as exc:
            playback_queue.put(None)
            playback_thread.join(timeout=2.0)
            self.get_logger().error(f"streaming dialog failed for {session_id}: {exc}")
            self._publish_playback_state(
                session_id=session_id,
                session_started_at_ms=session_started_at_ms,
                state="failed",
                latency_ms=int((monotonic() - started) * 1000),
                error=str(exc),
            )
            if not speaking_started:
                self._dispatch_state(
                    SessionEventType.DIALOG_READY,
                    session_id=session_id,
                    payload=DialogReply(reply_text="网络暂时不可用，请稍后再试。", session_id=session_id),
                )
            self._dispatch_state(SessionEventType.PLAYBACK_COMPLETE, session_id=session_id)

    def _run_structured_dialog_session(
        self,
        *,
        session_id: str,
        session_started_at_ms: int,
        clean_text: str,
        gateway_request,
    ) -> None:
        started = monotonic()
        try:
            result = self._openclaw.send_chat(
                session_key=f"assistant:{session_id}",
                message=gateway_request.message or clean_text,
                timeout_ms=self._config.openclaw_chat_timeout_ms,
                idle_after_content_ms=gateway_request.idle_after_content_ms,
            )
            spoken_reply = sanitize_spoken_reply_text(result.reply_text) or "好的。"
            envelope = DialogReplyEnvelope(
                session_id=session_id,
                reply_text=spoken_reply,
                created_at_ms=now_ms(),
                session_started_at_ms=session_started_at_ms,
                latency_ms=int((monotonic() - started) * 1000),
                actions=[
                    {"name": action.name, "arguments": action.arguments}
                    for action in result.actions
                ],
                run_id=result.run_id,
            )
        except Exception as exc:
            self.get_logger().error(f"OpenClaw request failed for {session_id}: {exc}")
            envelope = DialogReplyEnvelope(
                session_id=session_id,
                reply_text="网络暂时不可用，请稍后再试。",
                created_at_ms=now_ms(),
                session_started_at_ms=session_started_at_ms,
                latency_ms=int((monotonic() - started) * 1000),
                error=str(exc),
            )

        self._publish_dialog_reply(envelope)
        self._dispatch_state(
            SessionEventType.DIALOG_READY,
            session_id=session_id,
            payload=envelope.to_dialog_reply(),
        )

        spoken_reply = envelope.reply_text or "好的。"
        if envelope.actions:
            actions_ok = self._execute_actions(
                session_id=session_id,
                session_started_at_ms=session_started_at_ms,
                actions_payload=envelope.actions,
            )
            self._dispatch_state(
                SessionEventType.EXECUTION_COMPLETE if actions_ok else SessionEventType.EXECUTION_FAILED,
                session_id=session_id,
            )
            if not actions_ok:
                spoken_reply = "执行失败，请检查设备状态。"

        self._speak_text(
            session_id=session_id,
            session_started_at_ms=session_started_at_ms,
            text=spoken_reply,
        )

    def _start_reply_player(
        self,
        *,
        session_id: str,
        session_started_at_ms: int,
    ) -> tuple[Queue[str | None], Thread, dict[str, object]]:
        queue: Queue[str | None] = Queue()
        shared_state: dict[str, object] = {"error": None}
        worker = Thread(
            target=self._reply_player_loop,
            name=f"reply-player-{session_id[:8]}",
            kwargs={
                "session_id": session_id,
                "session_started_at_ms": session_started_at_ms,
                "queue": queue,
                "shared_state": shared_state,
            },
            daemon=True,
        )
        worker.start()
        return queue, worker, shared_state

    def _reply_player_loop(
        self,
        *,
        session_id: str,
        session_started_at_ms: int,
        queue: Queue[str | None],
        shared_state: dict[str, object],
    ) -> None:
        chunk_index = 0
        while True:
            chunk = queue.get()
            if chunk is None:
                return
            chunk_index += 1
            try:
                self._play_reply_chunk(
                    session_id=session_id,
                    session_started_at_ms=session_started_at_ms,
                    text=chunk,
                    chunk_index=chunk_index,
                )
            except Exception as exc:
                shared_state["error"] = str(exc)
                return

    def _play_reply_chunk(
        self,
        *,
        session_id: str,
        session_started_at_ms: int,
        text: str,
        chunk_index: int,
    ) -> None:
        spoken_text = text.strip()
        if not spoken_text:
            return
        self._play_tts_text(
            session_id=session_id,
            session_started_at_ms=session_started_at_ms,
            text=spoken_text,
            chunk_label=f"{session_id}-{chunk_index:02d}-{now_ms()}",
        )

    def _play_tts_text(
        self,
        *,
        session_id: str,
        session_started_at_ms: int,
        text: str,
        chunk_label: str,
    ) -> None:
        spoken_text = text.strip() or "好的。"
        request = TtsRequestEnvelope(
            session_id=session_id,
            text=spoken_text,
            created_at_ms=now_ms(),
            session_started_at_ms=session_started_at_ms,
        )
        self._tts_request_publisher.publish(String(data=request.to_json()))

        started = monotonic()
        playback_available = self._config.playback_enabled and bool(shutil.which("aplay"))
        if playback_available:
            raw_audio_path = self._tts_dir / f"{chunk_label}.s16le"
            try:
                self._stream_tts_to_playback(
                    session_id=session_id,
                    session_started_at_ms=session_started_at_ms,
                    text=spoken_text,
                    audio_path=raw_audio_path,
                    started=started,
                )
                self._publish_playback_state(
                    session_id=session_id,
                    session_started_at_ms=session_started_at_ms,
                    state="completed",
                    latency_ms=int((monotonic() - started) * 1000),
                    audio_path=str(raw_audio_path),
                )
                return
            except Exception as exc:
                self.get_logger().warning(f"streaming TTS failed for {session_id}, fallback to wav: {exc}")

        audio_path = self._tts_dir / f"{chunk_label}.wav"
        try:
            synthesis = self._piper.synthesize(spoken_text, voice=None)
            audio_path.write_bytes(synthesis.audio)
            self._publish_playback_state(
                session_id=session_id,
                session_started_at_ms=session_started_at_ms,
                state="synthesized",
                latency_ms=int((monotonic() - started) * 1000),
                audio_path=str(audio_path),
            )
            if playback_available:
                self._play_wav_file(
                    session_id=session_id,
                    session_started_at_ms=session_started_at_ms,
                    audio_path=audio_path,
                    text_length=len(spoken_text),
                    started=started,
                )
            self._publish_playback_state(
                session_id=session_id,
                session_started_at_ms=session_started_at_ms,
                state="completed",
                latency_ms=int((monotonic() - started) * 1000),
                audio_path=str(audio_path),
            )
        except Exception as exc:
            self._publish_playback_state(
                session_id=session_id,
                session_started_at_ms=session_started_at_ms,
                state="failed",
                latency_ms=int((monotonic() - started) * 1000),
                audio_path=str(audio_path) if audio_path.exists() else None,
                error=str(exc),
            )
            raise

    def _stream_tts_to_playback(
        self,
        *,
        session_id: str,
        session_started_at_ms: int,
        text: str,
        audio_path: Path,
        started: float,
    ) -> None:
        sample_rate_hz: int | None = None
        playback_process: subprocess.Popen[bytes] | None = None
        synthesized_published = False
        playing_published = False

        with audio_path.open("wb") as raw_audio_file:
            for event in self._piper.stream_synthesize(text, voice=None):
                if event.kind == "start":
                    sample_rate_hz = event.sample_rate_hz or 22050
                    if not synthesized_published:
                        self._publish_playback_state(
                            session_id=session_id,
                            session_started_at_ms=session_started_at_ms,
                            state="synthesized",
                            latency_ms=int((monotonic() - started) * 1000),
                            audio_path=str(audio_path),
                        )
                        synthesized_published = True
                    continue

                if event.kind == "audio":
                    if sample_rate_hz is None:
                        sample_rate_hz = 22050
                    if playback_process is None:
                        playback_process = subprocess.Popen(
                            [
                                "aplay",
                                "-q",
                                "-D",
                                self._config.audio_playback_device,
                                "-t",
                                "raw",
                                "-f",
                                "S16_LE",
                                "-r",
                                str(sample_rate_hz),
                            ],
                            stdin=subprocess.PIPE,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                        )
                        with self._playback_lock:
                            self._playback_process = playback_process
                            self._playback_interrupted.clear()
                        if not playing_published:
                            self._publish_playback_state(
                                session_id=session_id,
                                session_started_at_ms=session_started_at_ms,
                                state="playing",
                                latency_ms=int((monotonic() - started) * 1000),
                                audio_path=str(audio_path),
                            )
                            playing_published = True
                    raw_audio_file.write(event.audio)
                    raw_audio_file.flush()
                    if playback_process.stdin is None:
                        raise RuntimeError("aplay stdin unavailable")
                    playback_process.stdin.write(event.audio)
                    playback_process.stdin.flush()
                    continue

                if event.kind == "end":
                    break

        if playback_process is not None:
            if playback_process.stdin is not None:
                playback_process.stdin.close()
            try:
                return_code = playback_process.wait(timeout=max(10, min(120, len(text) * 2)))
            except subprocess.TimeoutExpired as exc:
                self._interrupt_playback_process()
                raise RuntimeError("playback timed out") from exc
            finally:
                with self._playback_lock:
                    if self._playback_process is playback_process:
                        self._playback_process = None

            if return_code != 0:
                if self._playback_interrupted.is_set():
                    raise RuntimeError("playback interrupted")
                raise RuntimeError(f"aplay exited with code {return_code}")

    def _play_wav_file(
        self,
        *,
        session_id: str,
        session_started_at_ms: int,
        audio_path: Path,
        text_length: int,
        started: float,
    ) -> None:
        self._publish_playback_state(
            session_id=session_id,
            session_started_at_ms=session_started_at_ms,
            state="playing",
            latency_ms=int((monotonic() - started) * 1000),
            audio_path=str(audio_path),
        )
        process = subprocess.Popen(
            ["aplay", "-q", "-D", self._config.audio_playback_device, str(audio_path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        with self._playback_lock:
            self._playback_process = process
            self._playback_interrupted.clear()
        try:
            return_code = process.wait(timeout=max(10, min(120, text_length * 2)))
        except subprocess.TimeoutExpired as exc:
            self._interrupt_playback_process()
            raise RuntimeError("playback timed out") from exc
        finally:
            with self._playback_lock:
                if self._playback_process is process:
                    self._playback_process = None

        if return_code != 0:
            if self._playback_interrupted.is_set():
                raise RuntimeError("playback interrupted")
            raise RuntimeError(f"aplay exited with code {return_code}")

    def _execute_actions(
        self,
        *,
        session_id: str,
        session_started_at_ms: int,
        actions_payload: list[dict[str, object]],
    ) -> bool:
        started = monotonic()
        receipts: list[dict[str, object]] = []
        ok = True

        for action in actions_payload:
            action_name = str(action.get("name", "")).strip()
            arguments = action.get("arguments")
            if not isinstance(arguments, dict):
                arguments = {}
            try:
                receipt = self._mcp_server.execute_skill_action(
                    SkillAction(name=action_name, arguments=arguments)
                )
                receipts.append(receipt.to_dict())
            except Exception as exc:
                ok = False
                receipts.append(
                    {
                        "ok": False,
                        "name": action_name,
                        "latency_ms": max(1, int((monotonic() - started) * 1000)),
                        "message": str(exc),
                    }
                )

        self._action_result_publisher.publish(
            String(
                data=ActionResultEnvelope(
                    session_id=session_id,
                    created_at_ms=now_ms(),
                    session_started_at_ms=session_started_at_ms,
                    latency_ms=int((monotonic() - started) * 1000),
                    receipts=receipts,
                    ok=ok,
                    error=None if ok else "one or more actions failed",
                ).to_json()
            )
        )
        return ok

    def _speak_text(
        self,
        *,
        session_id: str,
        session_started_at_ms: int,
        text: str,
    ) -> None:
        try:
            self._play_tts_text(
                session_id=session_id,
                session_started_at_ms=session_started_at_ms,
                text=text,
                chunk_label=f"{session_id}-{now_ms()}",
            )
        except Exception as exc:
            self.get_logger().error(f"TTS/playback failed for {session_id}: {exc}")
        finally:
            self._dispatch_state(SessionEventType.PLAYBACK_COMPLETE, session_id=session_id)

    def _compute_source_window_bytes(self) -> int:
        samples_per_window = max(
            1,
            int(self._config.audio_capture_source_sample_rate_hz * self._config.vad_frame_ms / 1000),
        )
        sample_width = alsa_sample_width_bytes(self._config.audio_capture_source_sample_format)
        return samples_per_window * self._config.audio_capture_source_channels * sample_width

    def _run_wake_word_loop(self) -> None:
        while not self._stop_event.is_set():
            if self._wake_pause_requested.is_set():
                self._wake_paused.set()
                sleep(0.05)
                continue

            self._wake_paused.clear()
            try:
                self._listen_for_wake_candidates()
            except Exception as exc:
                self.get_logger().error(f"wake listener error: {exc}")
                sleep(1.0)

    def _listen_for_wake_candidates(self) -> None:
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

            while not self._stop_event.is_set() and not self._wake_pause_requested.is_set():
                segment = self._read_next_voice_segment(
                    process.stdout,
                    allow_barge_in=self._config.barge_in_enabled,
                    respect_wake_suppression=True,
                )
                if not segment:
                    continue
                self._handle_wake_candidate(process.stdout, segment)
        finally:
            process.terminate()
            try:
                process.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=1.0)

    def _handle_wake_candidate(self, stream: BinaryIO, pcm_bytes: bytes) -> None:
        if self._session_lock.locked() and not (
            self._playback_active and self._config.barge_in_enabled
        ):
            return
        if self._wake_detection_suppressed(allow_barge_in=self._config.barge_in_enabled):
            return

        now = monotonic()
        if (now - self._last_wake_at) * 1000 < self._config.wake_word_cooldown_ms:
            return

        wake_audio_path = self._write_segment_wav(directory=self._wake_dir, pcm_bytes=pcm_bytes)
        started = monotonic()
        match, detected_language = self._match_wake_candidate(
            wake_audio_path=wake_audio_path,
            pcm_bytes=pcm_bytes,
        )
        if not match.detected:
            return

        session_id = uuid4().hex
        session_started_at_ms = now_ms()
        if self._playback_active and self._config.barge_in_enabled:
            if not self._prepare_barge_in_session(session_id=session_id):
                self.get_logger().info("barge-in wake ignored because playback session did not yield")
                return
        elif not self._session_lock.acquire(blocking=False):
            self.get_logger().info("wake word ignored because a session is already active")
            return

        self._last_wake_at = monotonic()
        self._dispatch_state(SessionEventType.START_LISTENING, session_id=session_id)
        self._publish_wake_event(
            session_id=session_id,
            session_started_at_ms=session_started_at_ms,
            match=match,
            audio_path=str(wake_audio_path),
            latency_ms=int((monotonic() - started) * 1000),
        )

        if match.command_text and not match.needs_followup_audio:
            self._start_session_thread(
                target=self._run_text_session,
                name=f"wake-inline-{session_id[:8]}",
                kwargs={
                    "session_id": session_id,
                    "session_started_at_ms": session_started_at_ms,
                    "source_file": str(wake_audio_path),
                    "input_text": match.command_text,
                    "trigger": "wake_word_inline",
                    "latency_ms": int((monotonic() - started) * 1000),
                    "language": detected_language or "zh",
                },
            )
            return

        try:
            followup_audio_path, followup_duration_ms, followup_text, followup_language, followup_error = (
                self._capture_live_audio_with_asr(
                    session_id=session_id,
                    trigger="wake_word_followup",
                    language="zh",
                    input_stream=stream,
                    timeout_s=self._config.wake_word_followup_timeout_seconds,
                    max_segment_duration_s=self._config.wake_word_followup_timeout_seconds,
                )
            )
        except Exception as exc:
            self.get_logger().info(f"wake word detected but follow-up capture failed: {exc}")
            self._reset_if_needed()
            self._release_session_lock()
            return

        self._start_session_thread(
            target=self._run_finalize_captured_audio_session,
            name=f"wake-followup-finalize-{session_id[:8]}",
            kwargs={
                "session_id": session_id,
                "session_started_at_ms": session_started_at_ms,
                "audio_path": followup_audio_path,
                "capture_duration_ms": followup_duration_ms,
                "input_text": followup_text,
                "trigger": "wake_word_followup",
                "language": followup_language,
                "asr_error": followup_error,
            },
        )

    def _prepare_barge_in_session(self, *, session_id: str) -> bool:
        active_session_id = self._state_machine.session_id
        if active_session_id:
            self._dispatch_state(SessionEventType.INTERRUPT, session_id=active_session_id)

        interrupted = self._interrupt_playback_process()
        if interrupted:
            self._publish_playback_state(
                session_id=active_session_id or session_id,
                session_started_at_ms=now_ms(),
                state="interrupted",
                latency_ms=0,
            )

        deadline = monotonic() + 1.5
        while self._session_lock.locked() and monotonic() < deadline:
            sleep(0.02)

        return self._session_lock.acquire(blocking=False)

    def _match_wake_candidate(
        self,
        *,
        wake_audio_path: Path,
        pcm_bytes: bytes,
    ) -> tuple[WakeWordMatch, str | None]:
        if self._active_wake_word_engine == "template_kws" and self._wake_word_detector is not None:
            detection = self._wake_word_detector.detect_pcm(pcm_bytes)
            if detection.detected:
                self.get_logger().info(
                    "wake detected by template_kws "
                    f"score={detection.score:.3f} threshold={detection.threshold:.3f} "
                    f"template={detection.template_name or '-'}"
                )
                return (
                    WakeWordMatch(
                        detected=True,
                        command_text="",
                        needs_followup_audio=True,
                        matched_phrase=self._config.wake_word_phrase,
                        match_mode="kws",
                    ),
                    "zh",
                )
            return (
                WakeWordMatch(
                    detected=False,
                    command_text="",
                    needs_followup_audio=False,
                ),
                None,
            )
        if self._active_wake_word_engine == "template_kws_unavailable":
            return (
                WakeWordMatch(
                    detected=False,
                    command_text="",
                    needs_followup_audio=False,
                ),
                None,
            )

        return self._match_wake_candidate_with_whisper(wake_audio_path)

    def _match_wake_candidate_with_whisper(
        self,
        wake_audio_path: Path,
    ) -> tuple[WakeWordMatch, str | None]:
        result = self._whisper.transcribe_file(str(wake_audio_path), language="zh")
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
                else:
                    self.get_logger().info(f"wake candidate miss: {candidate_text!r}")
            return match, result.language

        self.get_logger().info(
            f"wake detected by whisper_fallback mode={match.match_mode} phrase={match.matched_phrase!r}"
        )
        return match, result.language

    def _read_next_voice_segment(
        self,
        stream: BinaryIO,
        timeout_s: float | None = None,
        max_segment_duration_s: int | None = None,
        allow_barge_in: bool = False,
        respect_wake_suppression: bool = True,
    ) -> bytes | None:
        return self._read_next_voice_segment_streaming(
            stream,
            timeout_s=timeout_s,
            max_segment_duration_s=max_segment_duration_s,
            on_window=None,
            allow_barge_in=allow_barge_in,
            respect_wake_suppression=respect_wake_suppression,
        )

    def _read_next_voice_segment_streaming(
        self,
        stream: BinaryIO,
        *,
        timeout_s: float | None = None,
        max_segment_duration_s: int | None = None,
        on_window=None,
        allow_barge_in: bool = False,
        respect_wake_suppression: bool = True,
    ) -> bytes | None:
        deadline = monotonic() + timeout_s if timeout_s is not None else None
        prebuffer: deque[bytes] = deque(maxlen=self._preroll_windows)
        current: list[bytes] = []
        voiced_windows = 0
        trailing_silence = 0
        max_segment_windows = max(
            1,
            (
                (max_segment_duration_s or self._config.wake_word_followup_timeout_seconds) * 1000
            )
            // self._config.vad_frame_ms,
        )

        while not self._stop_event.is_set() and not self._wake_pause_requested.is_set():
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
            if respect_wake_suppression and self._wake_detection_suppressed(
                allow_barge_in=allow_barge_in
            ):
                prebuffer.clear()
                current = []
                voiced_windows = 0
                trailing_silence = 0
                continue

            is_voiced = self._voice_activity_detector.is_speech(processed_window)
            if current:
                current.append(processed_window)
                if on_window is not None:
                    on_window(processed_window)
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
                    if on_window is not None:
                        for buffered_window in current:
                            on_window(buffered_window)
                    voiced_windows = 1
                    trailing_silence = 0

        return None

    def _capture_live_audio_with_asr(
        self,
        *,
        session_id: str,
        trigger: str,
        language: str,
        input_stream: BinaryIO | None = None,
        timeout_s: float | None = None,
        max_segment_duration_s: int | None = None,
    ) -> tuple[Path, int, str, str | None, str | None]:
        process: subprocess.Popen[bytes] | None = None
        stream = input_stream
        started = monotonic()
        result_text = ""
        partial_text = ""
        result_language = None if language == "auto" else language
        stream_session: StreamingAsrSession | None = None

        if stream is None:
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

            try:
                stream_session = StreamingAsrSession(
                    whisper=self._whisper,
                    language=language,
                    sample_rate_hz=self._config.audio_sample_rate_hz,
                    channels=self._config.audio_channels,
                    require_streaming=self._config.asr_require_streaming,
                )
                stream_session.open()
            except Exception as exc:
                self.get_logger().error(f"streaming ASR unavailable for {session_id}: {exc}")
                raise

            def on_window(window: bytes) -> None:
                nonlocal partial_text, result_text, result_language
                if stream_session is None:
                    return
                try:
                    stream_session.send_audio(window)
                    current = stream_session.poll(timeout_s=0.0)
                    if current.language:
                        result_language = current.language
                    if current.partial_text and current.partial_text != partial_text:
                        partial_text = current.partial_text
                        self.get_logger().debug(
                            f"streaming ASR partial session_id={session_id} text={current.partial_text!r}"
                        )
                    if current.text:
                        result_text = current.text
                except Exception as exc:
                    self.get_logger().warning(f"streaming ASR stream dropped for {session_id}: {exc}")
                    raise

            pcm_bytes = self._read_next_voice_segment_streaming(
                stream,
                timeout_s=timeout_s,
                max_segment_duration_s=max_segment_duration_s,
                on_window=on_window,
                respect_wake_suppression=False,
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

            finalized = (
                stream_session.finish(
                    timeout_s=finalize_timeout_seconds(
                        audio_seconds=(
                            len(pcm_bytes)
                            / (
                                self._config.audio_sample_rate_hz
                                * self._config.audio_channels
                                * 2
                            )
                        ),
                        capture_timeout_s=timeout_s,
                    )
                )
                if stream_session is not None
                else None
            )
            if finalized is not None:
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
                    finalized.error if finalized is not None and finalized.error else None,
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

    def _capture_live_audio_segment(self, *, session_id: str) -> tuple[Path, int]:
        capture_path, duration_ms, _, _, _ = self._capture_live_audio_with_asr(
            session_id=session_id,
            trigger="manual_capture",
            language="auto",
            timeout_s=self._config.audio_capture_seconds,
            max_segment_duration_s=self._config.audio_capture_seconds,
        )
        return capture_path, duration_ms

    def _capture_audio_file(self, *, session_id: str) -> tuple[Path, int]:
        output_path = self._raw_dir / f"{session_id}.wav"
        needs_transform = (
            self._config.audio_capture_source_sample_format != "S16_LE"
            or self._config.audio_capture_source_sample_rate_hz != self._config.audio_sample_rate_hz
            or self._config.audio_capture_source_channels != self._config.audio_channels
            or self._config.audio_capture_channel_select != "left"
        )

        if needs_transform:
            command = build_arecord_raw_capture_command(
                device=self._config.audio_capture_device,
                sample_rate_hz=self._config.audio_capture_source_sample_rate_hz,
                channels=self._config.audio_capture_source_channels,
                duration_s=self._config.audio_capture_seconds,
                sample_format=self._config.audio_capture_source_sample_format,
            )
        else:
            command = build_arecord_command(
                device=self._config.audio_capture_device,
                sample_rate_hz=self._config.audio_sample_rate_hz,
                channels=self._config.audio_channels,
                duration_s=self._config.audio_capture_seconds,
                output_path=str(output_path),
                sample_format=self._config.audio_capture_source_sample_format,
            )

        started = monotonic()
        if needs_transform:
            completed = subprocess.run(
                command,
                check=True,
                stdout=subprocess.PIPE,
                timeout=max(2, self._config.audio_capture_seconds + 2),
            )
            converted = convert_pcm_to_s16_mono(
                completed.stdout,
                input_sample_format=self._config.audio_capture_source_sample_format,
                input_channels=self._config.audio_capture_source_channels,
                input_sample_rate_hz=self._config.audio_capture_source_sample_rate_hz,
                output_sample_rate_hz=self._config.audio_sample_rate_hz,
                channel_select=self._config.audio_capture_channel_select,
            )
            write_pcm_wav(
                str(output_path),
                converted,
                sample_rate_hz=self._config.audio_sample_rate_hz,
                channels=self._config.audio_channels,
            )
        else:
            subprocess.run(
                command,
                check=True,
                timeout=max(2, self._config.audio_capture_seconds + 2),
            )

        return output_path, int((monotonic() - started) * 1000)

    def _prepare_audio_segment(
        self,
        *,
        session_id: str,
        source_path: Path,
        session_started_at_ms: int,
    ) -> Path:
        segment_path = self._segment_dir / f"{session_id}.wav"
        try:
            trimmed = trim_wav_file(
                str(source_path),
                str(segment_path),
                frame_ms=self._config.vad_frame_ms,
                rms_threshold=self._config.vad_rms_threshold,
                preroll_ms=self._config.vad_preroll_ms,
                postroll_ms=self._config.vad_postroll_ms,
            )
            self.get_logger().info(
                "manual segment ready; "
                f"session_id={session_id} voiced={trimmed.voiced} "
                f"duration_ms={trimmed.trimmed_duration_ms}/{trimmed.original_duration_ms}"
            )
            return Path(trimmed.output_path)
        except Exception as exc:
            self.get_logger().error(f"segment trimming failed for {source_path}: {exc}")
            return source_path

    def _pause_wake_listener(self) -> bool:
        if not self._config.wake_word_enabled or self._wake_thread is None:
            return False
        self._wake_pause_requested.set()
        deadline = monotonic() + 3.0
        while monotonic() < deadline:
            if self._wake_paused.is_set():
                return True
            sleep(0.05)
        raise RuntimeError("wake listener did not pause in time")

    def _resume_wake_listener(self) -> None:
        self._wake_pause_requested.clear()
        self._wake_paused.clear()

    def _interrupt_playback_process(self) -> bool:
        with self._playback_lock:
            process = self._playback_process
            if process is None:
                return False
            self._playback_interrupted.set()
            process.terminate()
        try:
            process.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=1.0)
        return True

    def _wake_detection_suppressed(self, *, allow_barge_in: bool = False) -> bool:
        return wake_detection_suppressed(
            playback_active=self._playback_active,
            playback_suppressed_until=self._playback_suppressed_until,
            noise_suppressed_until=self._noise_suppressed_until,
            now=monotonic(),
            barge_in_enabled=self._config.barge_in_enabled,
            allow_barge_in=allow_barge_in,
        )

    def _publish_audio_capture(
        self,
        *,
        session_id: str,
        file_path: str,
        session_started_at_ms: int,
        duration_ms: int,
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
                ).to_json()
            )
        )

    def _publish_audio_segment(
        self,
        *,
        session_id: str,
        file_path: str,
        session_started_at_ms: int,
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
                ).to_json()
            )
        )

    def _publish_wake_event(
        self,
        *,
        session_id: str,
        session_started_at_ms: int,
        match: WakeWordMatch,
        audio_path: str,
        latency_ms: int,
    ) -> None:
        self._wake_publisher.publish(
            String(
                data=AsrTextEnvelope(
                    session_id=session_id,
                    text=match.command_text,
                    created_at_ms=now_ms(),
                    session_started_at_ms=session_started_at_ms,
                    latency_ms=latency_ms,
                    source_file=audio_path,
                    language="zh",
                    trigger="wake_word_detected",
                    wake_phrase=self._config.wake_word_phrase,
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
                ).to_json()
            )
        )

    def _publish_dialog_reply(self, envelope: DialogReplyEnvelope) -> None:
        self._dialog_publisher.publish(String(data=envelope.to_json()))

    def _publish_playback_state(
        self,
        *,
        session_id: str,
        session_started_at_ms: int,
        state: str,
        latency_ms: int,
        audio_path: str | None = None,
        error: str | None = None,
    ) -> None:
        self._playback_publisher.publish(
            String(
                data=PlaybackStateEnvelope(
                    session_id=session_id,
                    state=state,
                    created_at_ms=now_ms(),
                    session_started_at_ms=session_started_at_ms,
                    latency_ms=latency_ms,
                    audio_path=audio_path,
                    error=error,
                ).to_json()
            )
        )
        playback_state = apply_playback_state(
            playback_active=self._playback_active,
            playback_suppressed_until=self._playback_suppressed_until,
            state=state,
            now=monotonic(),
            suppress_ms=self._config.wake_word_playback_suppress_ms,
        )
        self._playback_active = playback_state.playback_active
        self._playback_suppressed_until = playback_state.playback_suppressed_until

    def _dispatch_state(
        self,
        event_type: SessionEventType,
        *,
        session_id: str | None = None,
        payload: object | None = None,
    ) -> None:
        try:
            transition = self._state_machine.handle(
                SessionEvent(kind=event_type, session_id=session_id, payload=payload)
            )
        except InvalidTransitionError as exc:
            self.get_logger().debug(
                f"ignored invalid transition state={self._state_machine.state.value} "
                f"event={event_type.value}: {exc}"
            )
            return
        self._publish_transition(transition)

    def _publish_transition(self, transition: TransitionResult) -> None:
        self._state_publisher.publish(
            String(
                data=AssistantStateEnvelope.from_transition(
                    session_id=transition.session_id,
                    state_from=transition.state_from.value,
                    state_to=transition.state_to.value,
                    reason=transition.reason,
                    payload=transition.payload,
                ).to_json()
            )
        )

    def _reset_if_needed(self) -> None:
        if self._state_machine.state is AssistantState.IDLE:
            return
        self._dispatch_state(SessionEventType.RESET)

    def _finish_session(self) -> None:
        self._reset_if_needed()
        self._release_session_lock()

    def _release_session_lock(self) -> None:
        if self._session_lock.locked():
            self._session_lock.release()

    def _write_segment_wav(self, *, directory: Path, pcm_bytes: bytes) -> Path:
        audio_path = directory / f"{uuid4().hex}.wav"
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
    node = VoiceTerminalNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()
