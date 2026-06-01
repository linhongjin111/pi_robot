from __future__ import annotations

from uuid import uuid4

from std_msgs.msg import String
from std_srvs.srv import Trigger

from ._ros import Node, rclpy, require_rclpy
from ..core.config import EndpointConfig
from ..core.contracts import DialogReply
from ..core.envelopes import (
    ActionResultEnvelope,
    AsrTextEnvelope,
    AssistantStateEnvelope,
    AudioSegmentEnvelope,
    CaptureRequestEnvelope,
    DialogChunkEnvelope,
    DialogReplyEnvelope,
    DialogRequestEnvelope,
    PlaybackStateEnvelope,
    ToolCallEnvelope,
    TtsRequestEnvelope,
    now_ms,
)
from ..core.llm_router import LLMRouter
from ..core.local_intent import LocalIntentFastPath
from ..core.session_orchestrator import SessionOrchestrator
from ..core.state_machine import AssistantState, SessionEventType, TransitionResult
from ..core.topics import (
    ASSISTANT_ACTION_RESULT_TOPIC,
    ASSISTANT_ASR_TEXT_TOPIC,
    ASSISTANT_AUDIO_SEGMENT_TOPIC,
    ASSISTANT_CAPTURE_AUDIO_SERVICE,
    ASSISTANT_CAPTURE_REQUEST_TOPIC,
    ASSISTANT_DIALOG_CHUNK_TOPIC,
    ASSISTANT_DIALOG_REPLY_TOPIC,
    ASSISTANT_DIALOG_REQUEST_TOPIC,
    ASSISTANT_PLAYBACK_STATE_TOPIC,
    ASSISTANT_STATE_TOPIC,
    ASSISTANT_TOOL_CALL_TOPIC,
    ASSISTANT_TTS_TEXT_TOPIC,
    ASSISTANT_WAKE_EVENT_TOPIC,
)


class _NoopConnector:
    def send_chat(self, **kwargs):
        raise AssertionError("connector should not be called inside session_orchestrator_node")


class SessionOrchestratorNode(Node):
    def __init__(self) -> None:
        super().__init__("session_orchestrator_node")
        self._config = EndpointConfig.from_env()
        self._orchestrator = SessionOrchestrator(
            llm_router=LLMRouter(
                _NoopConnector(),
                local_intent=LocalIntentFastPath(),
                enable_fast_path="local_first" in self._config.assistant_runtime_mode.lower(),
            )
        )
        self._capture_request_publisher = self.create_publisher(
            String, ASSISTANT_CAPTURE_REQUEST_TOPIC, 10
        )
        self._dialog_request_publisher = self.create_publisher(
            String, ASSISTANT_DIALOG_REQUEST_TOPIC, 10
        )
        self._tool_call_publisher = self.create_publisher(String, ASSISTANT_TOOL_CALL_TOPIC, 10)
        self._tts_request_publisher = self.create_publisher(String, ASSISTANT_TTS_TEXT_TOPIC, 10)
        self._state_publisher = self.create_publisher(String, ASSISTANT_STATE_TOPIC, 10)
        self._dialog_publisher = self.create_publisher(String, ASSISTANT_DIALOG_REPLY_TOPIC, 10)

        self._capture_service = self.create_service(
            Trigger,
            ASSISTANT_CAPTURE_AUDIO_SERVICE,
            self._handle_capture_audio,
        )
        self._wake_subscription = self.create_subscription(
            String, ASSISTANT_WAKE_EVENT_TOPIC, self._handle_wake_event, 10
        )
        self._audio_segment_subscription = self.create_subscription(
            String, ASSISTANT_AUDIO_SEGMENT_TOPIC, self._handle_audio_segment, 10
        )
        self._asr_subscription = self.create_subscription(
            String, ASSISTANT_ASR_TEXT_TOPIC, self._handle_asr_text, 10
        )
        self._dialog_chunk_subscription = self.create_subscription(
            String, ASSISTANT_DIALOG_CHUNK_TOPIC, self._handle_dialog_chunk, 10
        )
        self._dialog_subscription = self.create_subscription(
            String, ASSISTANT_DIALOG_REPLY_TOPIC, self._handle_dialog_reply, 10
        )
        self._action_subscription = self.create_subscription(
            String, ASSISTANT_ACTION_RESULT_TOPIC, self._handle_action_result, 10
        )
        self._playback_subscription = self.create_subscription(
            String, ASSISTANT_PLAYBACK_STATE_TOPIC, self._handle_playback_state, 10
        )

        self._pending_spoken_reply: dict[str, str] = {}
        self._streaming_sessions: set[str] = set()
        self._suppress_action_success_reply_sessions: set[str] = set()
        self._ignored_dialog_publications: set[tuple[str, int]] = set()
        self.get_logger().info(
            "session_orchestrator_node started; "
            f"fast_path={'local_first' in self._config.assistant_runtime_mode.lower()}"
        )

    def _handle_capture_audio(
        self, request: Trigger.Request, response: Trigger.Response
    ) -> Trigger.Response:
        del request
        if self._orchestrator.state is not AssistantState.IDLE:
            response.success = False
            response.message = "assistant busy"
            return response

        session_id = uuid4().hex
        session_started_at_ms = now_ms()
        self._dispatch_state(SessionEventType.START_LISTENING, session_id=session_id)
        self._publish_capture_request(
            CaptureRequestEnvelope(
                session_id=session_id,
                created_at_ms=now_ms(),
                session_started_at_ms=session_started_at_ms,
                trigger="manual_capture",
                language="auto",
            )
        )
        response.success = True
        response.message = session_id
        return response

    def _handle_wake_event(self, msg: String) -> None:
        wake = AsrTextEnvelope.from_json(msg.data)
        if self._orchestrator.state is AssistantState.SPEAKING and self._config.barge_in_enabled:
            self._dispatch_state(SessionEventType.INTERRUPT, session_id=wake.session_id)
        elif self._orchestrator.state is not AssistantState.IDLE:
            self.get_logger().info(
                f"wake event ignored because assistant is busy state={self._orchestrator.state.value}"
            )
            return
        else:
            self._dispatch_state(SessionEventType.START_LISTENING, session_id=wake.session_id)

        self._publish_capture_request(
            CaptureRequestEnvelope(
                session_id=wake.session_id,
                created_at_ms=now_ms(),
                session_started_at_ms=wake.session_started_at_ms,
                trigger=wake.trigger or "wake_word_detected",
                language=wake.language or "zh",
                prebuffer_source_file=wake.source_file or None,
                interrupt_playback=self._config.barge_in_enabled,
                wake_ack_text=(
                    self._config.wake_word_ack_text
                    if self._config.wake_word_ack_enabled and "wake_word" in (wake.trigger or "")
                    else None
                ),
            )
        )

    def _handle_audio_segment(self, msg: String) -> None:
        segment = AudioSegmentEnvelope.from_json(msg.data)
        self._dispatch_state(SessionEventType.END_OF_SPEECH, session_id=segment.session_id)
        self._dispatch_state(SessionEventType.START_ASR, session_id=segment.session_id)

    def _handle_asr_text(self, msg: String) -> None:
        asr = AsrTextEnvelope.from_json(msg.data)
        self._ensure_asr_completion_path(asr.session_id)
        self._dispatch_state(SessionEventType.ASR_COMPLETE, session_id=asr.session_id)
        plan = self._orchestrator.plan_dialog(
            session_id=asr.session_id,
            session_started_at_ms=asr.session_started_at_ms,
            input_text=asr.text,
            asr_error=asr.error,
        )
        if plan.envelope is not None:
            self._process_dialog_reply(
                plan.envelope,
                allow_immediate_speech=True,
                publish_to_topic=True,
            )
            return

        if plan.route_selection is None:
            return

        route_selection = plan.route_selection
        request = DialogRequestEnvelope(
            session_id=asr.session_id,
            text=route_selection.clean_text,
            created_at_ms=now_ms(),
            session_started_at_ms=asr.session_started_at_ms,
            route_type=route_selection.route_type,
            gateway_message=(route_selection.gateway_request.message if route_selection.gateway_request else ""),
            idle_after_content_ms=(
                route_selection.gateway_request.idle_after_content_ms
                if route_selection.gateway_request
                else self._config.openclaw_idle_after_content_ms
            ),
            trigger=asr.trigger,
            language=asr.language,
        )
        self._dialog_request_publisher.publish(String(data=request.to_json()))

    def _handle_dialog_chunk(self, msg: String) -> None:
        chunk = DialogChunkEnvelope.from_json(msg.data)
        if chunk.session_id not in self._streaming_sessions:
            self._streaming_sessions.add(chunk.session_id)
            self._dispatch_state(
                SessionEventType.DIALOG_READY,
                session_id=chunk.session_id,
                payload=DialogReply(reply_text=chunk.text, session_id=chunk.session_id),
            )
        self._tts_request_publisher.publish(
            String(
                data=TtsRequestEnvelope(
                    session_id=chunk.session_id,
                    text=chunk.text,
                    created_at_ms=now_ms(),
                    session_started_at_ms=chunk.session_started_at_ms,
                    is_final_chunk=chunk.is_final_chunk,
                ).to_json()
            )
        )

    def _handle_dialog_reply(self, msg: String) -> None:
        envelope = DialogReplyEnvelope.from_json(msg.data)
        publication_key = (envelope.session_id, envelope.created_at_ms)
        if publication_key in self._ignored_dialog_publications:
            self._ignored_dialog_publications.remove(publication_key)
            return
        self._process_dialog_reply(
            envelope,
            allow_immediate_speech=envelope.session_id not in self._streaming_sessions,
            publish_to_topic=False,
        )

    def _process_dialog_reply(
        self,
        envelope: DialogReplyEnvelope,
        *,
        allow_immediate_speech: bool,
        publish_to_topic: bool,
    ) -> None:
        if publish_to_topic:
            self._ignored_dialog_publications.add((envelope.session_id, envelope.created_at_ms))
            self._dialog_publisher.publish(String(data=envelope.to_json()))
        if allow_immediate_speech:
            self._dispatch_state(
                SessionEventType.DIALOG_READY,
                session_id=envelope.session_id,
                payload=envelope.to_dialog_reply(),
            )

        spoken_reply = envelope.reply_text or "好的。"
        if envelope.actions:
            if envelope.session_id in self._streaming_sessions:
                self._pending_spoken_reply.pop(envelope.session_id, None)
                self._suppress_action_success_reply_sessions.add(envelope.session_id)
            else:
                self._pending_spoken_reply[envelope.session_id] = spoken_reply
            self._tool_call_publisher.publish(
                String(
                    data=ToolCallEnvelope(
                        session_id=envelope.session_id,
                        created_at_ms=now_ms(),
                        session_started_at_ms=envelope.session_started_at_ms,
                        actions=envelope.actions,
                    ).to_json()
                )
            )
            return

        if envelope.session_id in self._streaming_sessions:
            self._tts_request_publisher.publish(
                String(
                    data=TtsRequestEnvelope(
                        session_id=envelope.session_id,
                        text="",
                        created_at_ms=now_ms(),
                        session_started_at_ms=envelope.session_started_at_ms,
                        is_final_chunk=True,
                    ).to_json()
                )
            )
            return

        self._tts_request_publisher.publish(
            String(
                data=TtsRequestEnvelope(
                    session_id=envelope.session_id,
                    text=spoken_reply,
                    created_at_ms=now_ms(),
                    session_started_at_ms=envelope.session_started_at_ms,
                    is_final_chunk=True,
                ).to_json()
            )
        )

    def _ensure_asr_completion_path(self, session_id: str) -> None:
        if self._orchestrator.state is AssistantState.LISTENING:
            self.get_logger().warning(
                "ASR result arrived while still LISTENING; recovering missing audio segment "
                f"transition session_id={session_id}"
            )
            self._dispatch_state(SessionEventType.END_OF_SPEECH, session_id=session_id)

        if self._orchestrator.state is AssistantState.ENDPOINTING:
            self._dispatch_state(SessionEventType.START_ASR, session_id=session_id)

    def _handle_action_result(self, msg: String) -> None:
        envelope = ActionResultEnvelope.from_json(msg.data)
        if envelope.source != "session_orchestrator":
            return
        self._dispatch_state(
            SessionEventType.EXECUTION_COMPLETE if envelope.ok else SessionEventType.EXECUTION_FAILED,
            session_id=envelope.session_id,
        )
        suppress_success_reply = (
            envelope.ok
            and envelope.session_id in self._suppress_action_success_reply_sessions
        )
        self._suppress_action_success_reply_sessions.discard(envelope.session_id)
        spoken_reply = self._pending_spoken_reply.pop(envelope.session_id, "")
        if suppress_success_reply:
            spoken_reply = ""
        elif not spoken_reply:
            spoken_reply = "执行失败，请检查设备状态。" if not envelope.ok else "好的。"
        if not envelope.ok:
            spoken_reply = "执行失败，请检查设备状态。"
        self._tts_request_publisher.publish(
            String(
                data=TtsRequestEnvelope(
                    session_id=envelope.session_id,
                    text=spoken_reply,
                    created_at_ms=now_ms(),
                    session_started_at_ms=envelope.session_started_at_ms,
                    is_final_chunk=True,
                ).to_json()
            )
        )

    def _handle_playback_state(self, msg: String) -> None:
        envelope = PlaybackStateEnvelope.from_json(msg.data)
        if envelope.state not in {"completed", "failed"}:
            return
        self._streaming_sessions.discard(envelope.session_id)
        self._dispatch_state(SessionEventType.PLAYBACK_COMPLETE, session_id=envelope.session_id)

    def _publish_capture_request(self, envelope: CaptureRequestEnvelope) -> None:
        self._capture_request_publisher.publish(String(data=envelope.to_json()))

    def _dispatch_state(
        self,
        event_type: SessionEventType,
        *,
        session_id: str | None = None,
        payload: object | None = None,
    ) -> None:
        transition = self._orchestrator.dispatch(
            event_type,
            session_id=session_id,
            payload=payload,
        )
        if transition is None:
            self.get_logger().debug(
                f"ignored invalid transition state={self._orchestrator.state.value} event={event_type.value}"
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


def main(args: list[str] | None = None) -> None:
    require_rclpy()
    rclpy.init(args=args)
    node = SessionOrchestratorNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()
