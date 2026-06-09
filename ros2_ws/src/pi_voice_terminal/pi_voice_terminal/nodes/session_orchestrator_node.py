from __future__ import annotations

from uuid import uuid4

from std_msgs.msg import String
from std_srvs.srv import Trigger

from ._ros import Node, rclpy, require_rclpy
from ..core.config import EndpointConfig
from ..core.conversation import (
    ConversationContext,
    ConversationMemory,
    is_conversation_end_phrase,
    new_conversation_id,
)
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

        self._streaming_sessions: set[str] = set()
        self._ignored_dialog_publications: set[tuple[str, int]] = set()
        self._active_conversation: ConversationContext | None = None
        self._session_to_conversation: dict[str, str] = {}
        self._session_turn_indexes: dict[str, int] = {}
        self._conversation_memory = ConversationMemory()
        self._close_after_playback_sessions: set[str] = set()
        self._followup_after_playback_sessions: set[str] = set()
        self._dialog_requests_by_session: dict[str, DialogRequestEnvelope] = {}
        self._pending_tool_answer_requests: dict[str, DialogRequestEnvelope] = {}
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
        conversation = self._start_conversation(
            session_id=session_id,
            started_at_ms=session_started_at_ms,
        )
        self._dispatch_state(SessionEventType.START_LISTENING, session_id=session_id)
        self._publish_capture_request(
            CaptureRequestEnvelope(
                session_id=session_id,
                created_at_ms=now_ms(),
                session_started_at_ms=session_started_at_ms,
                trigger="manual_capture",
                language="auto",
                conversation_id=conversation.conversation_id,
                turn_index=conversation.turn_count,
            )
        )
        response.success = True
        response.message = session_id
        return response

    def _handle_wake_event(self, msg: String) -> None:
        wake = AsrTextEnvelope.from_json(msg.data)
        if self._orchestrator.state is AssistantState.SPEAKING and self._config.barge_in_enabled:
            self._end_active_conversation()
            self._dispatch_state(SessionEventType.INTERRUPT, session_id=wake.session_id)
        elif self._orchestrator.state is not AssistantState.IDLE:
            self.get_logger().info(
                f"wake event ignored because assistant is busy state={self._orchestrator.state.value}"
            )
            return
        else:
            self._dispatch_state(SessionEventType.START_LISTENING, session_id=wake.session_id)

        conversation = self._start_conversation(
            session_id=wake.session_id,
            started_at_ms=wake.session_started_at_ms,
            conversation_id=wake.conversation_id,
        )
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
                conversation_id=conversation.conversation_id,
                turn_index=conversation.turn_count,
            )
        )

    def _handle_audio_segment(self, msg: String) -> None:
        segment = AudioSegmentEnvelope.from_json(msg.data)
        self._bind_session_to_conversation(
            session_id=segment.session_id,
            conversation_id=segment.conversation_id,
            turn_index=segment.turn_index,
        )
        self._dispatch_state(SessionEventType.END_OF_SPEECH, session_id=segment.session_id)
        self._dispatch_state(SessionEventType.START_ASR, session_id=segment.session_id)

    def _handle_asr_text(self, msg: String) -> None:
        asr = AsrTextEnvelope.from_json(msg.data)
        conversation = self._conversation_for_session(
            session_id=asr.session_id,
            conversation_id=asr.conversation_id,
            turn_index=asr.turn_index,
            started_at_ms=asr.session_started_at_ms,
        )
        self._ensure_asr_completion_path(asr.session_id)
        self._dispatch_state(SessionEventType.ASR_COMPLETE, session_id=asr.session_id)
        clean_text = asr.text.strip()
        self.get_logger().info(
            "asr_text "
            f"session_id={asr.session_id} "
            f"conversation_id={asr.conversation_id or ''} "
            f"turn_index={asr.turn_index} "
            f"trigger={asr.trigger or ''} "
            f"text={clean_text!r}"
        )
        if conversation is not None:
            conversation.last_activity_at_ms = asr.created_at_ms

        if self._handle_conversation_control_asr(asr=asr, conversation=conversation):
            return

        context_messages = (
            self._conversation_memory.recent_messages(
                conversation_id=conversation.conversation_id,
                max_turns=self._config.llm_history_max_turns,
            )
            if conversation is not None
            else []
        )
        if conversation is not None and clean_text:
            conversation.no_speech_count = 0
            self._conversation_memory.append(
                conversation_id=conversation.conversation_id,
                role="user",
                text=clean_text,
                session_id=asr.session_id,
                created_at_ms=asr.created_at_ms,
            )

        conversation_id = conversation.conversation_id if conversation is not None else asr.conversation_id
        turn_index = self._turn_index_for_session(asr.session_id, fallback=asr.turn_index)
        plan = self._orchestrator.plan_dialog(
            session_id=asr.session_id,
            session_started_at_ms=asr.session_started_at_ms,
            input_text=clean_text,
            asr_error=asr.error,
        )
        if plan.envelope is not None:
            if plan.route_type == "local_fast_path":
                action_names = ",".join(action["name"] for action in plan.envelope.actions)
                self.get_logger().info(
                    "local_fast_path_match "
                    f"session_id={asr.session_id} "
                    f"conversation_id={conversation_id or ''} "
                    f"turn_index={turn_index} "
                    f"actions={action_names or 'none'} "
                    f"text={clean_text!r}"
                )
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
            conversation_id=conversation_id,
            turn_index=turn_index,
            context_messages=context_messages,
        )
        self._dialog_requests_by_session[asr.session_id] = request
        self._dialog_request_publisher.publish(String(data=request.to_json()))

    def _handle_dialog_chunk(self, msg: String) -> None:
        chunk = DialogChunkEnvelope.from_json(msg.data)
        self._bind_session_to_conversation(
            session_id=chunk.session_id,
            conversation_id=chunk.conversation_id,
            turn_index=chunk.turn_index,
        )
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
                    conversation_id=chunk.conversation_id,
                    turn_index=chunk.turn_index,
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
        spoken_reply = envelope.reply_text.strip()
        actions = envelope.actions
        has_streamed_reply = envelope.session_id in self._streaming_sessions
        if self._actions_start_focus_session(actions):
            self._mark_close_after_playback(envelope.session_id)
        if actions and not spoken_reply and not has_streamed_reply:
            self.get_logger().warning(
                "dialog reply contained actions without spoken answer; "
                f"will request final answer after tool execution session_id={envelope.session_id}"
            )
            if original_request := self._dialog_requests_by_session.get(envelope.session_id):
                self._pending_tool_answer_requests[envelope.session_id] = original_request

        if publish_to_topic:
            self._ignored_dialog_publications.add((envelope.session_id, envelope.created_at_ms))
            self._dialog_publisher.publish(String(data=envelope.to_json()))
        if allow_immediate_speech:
            self._dispatch_state(
                SessionEventType.DIALOG_READY,
                session_id=envelope.session_id,
                payload=DialogReply(
                    reply_text=spoken_reply,
                    actions=envelope.to_dialog_reply().actions if actions else [],
                    session_id=envelope.session_id,
                ),
            )

        conversation_id = self._conversation_id_for_session(envelope.session_id) or envelope.conversation_id
        turn_index = self._turn_index_for_session(envelope.session_id, fallback=envelope.turn_index)
        if conversation_id and spoken_reply:
            self._conversation_memory.append(
                conversation_id=conversation_id,
                role="assistant",
                text=spoken_reply,
                session_id=envelope.session_id,
                created_at_ms=envelope.created_at_ms,
            )
        if actions:
            self._tool_call_publisher.publish(
                String(
                    data=ToolCallEnvelope(
                        session_id=envelope.session_id,
                        created_at_ms=now_ms(),
                        session_started_at_ms=envelope.session_started_at_ms,
                        actions=actions,
                    ).to_json()
                )
            )
            if not spoken_reply and not has_streamed_reply:
                return

        if envelope.session_id in self._streaming_sessions:
            self._mark_followup_after_playback(envelope.session_id)
            self._tts_request_publisher.publish(
                String(
                    data=TtsRequestEnvelope(
                        session_id=envelope.session_id,
                        text="",
                        created_at_ms=now_ms(),
                        session_started_at_ms=envelope.session_started_at_ms,
                        is_final_chunk=True,
                        conversation_id=conversation_id,
                        turn_index=turn_index,
                    ).to_json()
                )
            )
            return

        self._mark_followup_after_playback(envelope.session_id)
        self._tts_request_publisher.publish(
            String(
                data=TtsRequestEnvelope(
                    session_id=envelope.session_id,
                    text=spoken_reply or "我在，你说。",
                    created_at_ms=now_ms(),
                    session_started_at_ms=envelope.session_started_at_ms,
                    is_final_chunk=True,
                    conversation_id=conversation_id,
                    turn_index=turn_index,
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
        if original_request := self._pending_tool_answer_requests.pop(envelope.session_id, None):
            self._publish_tool_result_followup_request(original_request, envelope)
            return
        spoken_reply = ""
        if not envelope.ok:
            spoken_reply = "执行失败，请检查设备状态。"
        if not spoken_reply:
            return
        self._mark_followup_after_playback(envelope.session_id)
        self._tts_request_publisher.publish(
            String(
                data=TtsRequestEnvelope(
                    session_id=envelope.session_id,
                    text=spoken_reply,
                    created_at_ms=now_ms(),
                    session_started_at_ms=envelope.session_started_at_ms,
                    is_final_chunk=True,
                    conversation_id=self._conversation_id_for_session(envelope.session_id),
                    turn_index=self._turn_index_for_session(envelope.session_id),
                ).to_json()
            )
        )

    def _publish_tool_result_followup_request(
        self,
        original_request: DialogRequestEnvelope,
        action_result: ActionResultEnvelope,
    ) -> None:
        receipt_summary = self._format_tool_receipts_for_followup(action_result)
        followup_prompt = (
            "你刚才已经调用了本地工具，现在工具执行结果如下：\n"
            f"{receipt_summary}\n\n"
            "请根据用户原话给出最终中文回答。\n"
            "要求：\n"
            "1. 必须正面回答用户问题，不能只说“好的”。\n"
            "2. 不要再调用工具，工具动作已经执行完成。\n"
            "3. 如果工具执行失败，要用自然语言说明失败原因和下一步建议。\n\n"
            f"用户原话：{original_request.text}"
        )
        followup_request = DialogRequestEnvelope(
            session_id=original_request.session_id,
            text=original_request.text,
            created_at_ms=now_ms(),
            session_started_at_ms=original_request.session_started_at_ms,
            route_type=original_request.route_type,
            gateway_message=followup_prompt,
            idle_after_content_ms=original_request.idle_after_content_ms,
            trigger=original_request.trigger,
            language=original_request.language,
            conversation_id=original_request.conversation_id,
            turn_index=original_request.turn_index,
            context_messages=original_request.context_messages,
            allow_tools=False,
        )
        self._dialog_requests_by_session[original_request.session_id] = followup_request
        self.get_logger().info(
            "tool_result_followup_request "
            f"session_id={original_request.session_id} "
            f"ok={action_result.ok} "
            f"receipts={len(action_result.receipts)}"
        )
        self._dialog_request_publisher.publish(String(data=followup_request.to_json()))

    def _format_tool_receipts_for_followup(self, envelope: ActionResultEnvelope) -> str:
        if not envelope.receipts:
            return f"- 工具执行{'成功' if envelope.ok else '失败'}。"
        lines: list[str] = []
        for receipt in envelope.receipts:
            if not isinstance(receipt, dict):
                continue
            name = str(receipt.get("name") or "unknown")
            ok = bool(receipt.get("ok", envelope.ok))
            message = str(receipt.get("message") or receipt.get("error") or "").strip()
            latency_ms = receipt.get("latency_ms")
            status = "成功" if ok else "失败"
            detail = f"，{message}" if message else ""
            if isinstance(latency_ms, (int, float)):
                detail = f"{detail}，耗时 {int(latency_ms)}ms"
            lines.append(f"- {name}: {status}{detail}")
        if lines:
            return "\n".join(lines)
        return f"- 工具执行{'成功' if envelope.ok else '失败'}。"

    def _handle_playback_state(self, msg: String) -> None:
        envelope = PlaybackStateEnvelope.from_json(msg.data)
        if envelope.state not in {"completed", "failed"}:
            return
        self._ensure_conversation_runtime_fields()
        final_reply_playback = envelope.session_id in self._followup_after_playback_sessions
        if not final_reply_playback and self._orchestrator.state is not AssistantState.SPEAKING:
            return
        self._streaming_sessions.discard(envelope.session_id)
        if (
            envelope.state == "completed"
            and final_reply_playback
            and self._maybe_start_followup_after_playback(envelope)
        ):
            return
        self._dispatch_state(SessionEventType.PLAYBACK_COMPLETE, session_id=envelope.session_id)
        self._cleanup_session(envelope.session_id)

    def _start_conversation(
        self,
        *,
        session_id: str,
        started_at_ms: int,
        conversation_id: str | None = None,
    ) -> ConversationContext:
        context = ConversationContext(
            conversation_id=conversation_id or new_conversation_id(),
            started_at_ms=started_at_ms,
            last_activity_at_ms=started_at_ms,
            turn_count=1,
        )
        self._active_conversation = context
        self._session_to_conversation[session_id] = context.conversation_id
        self._session_turn_indexes[session_id] = context.turn_count
        return context

    def _start_followup_turn(self, conversation: ConversationContext) -> tuple[str, int]:
        session_id = uuid4().hex
        conversation.turn_count += 1
        conversation.last_activity_at_ms = now_ms()
        self._session_to_conversation[session_id] = conversation.conversation_id
        self._session_turn_indexes[session_id] = conversation.turn_count
        return session_id, conversation.turn_count

    def _bind_session_to_conversation(
        self,
        *,
        session_id: str,
        conversation_id: str | None,
        turn_index: int,
    ) -> None:
        self._ensure_conversation_runtime_fields()
        if conversation_id:
            self._session_to_conversation[session_id] = conversation_id
        if turn_index > 0:
            self._session_turn_indexes[session_id] = turn_index

    def _conversation_for_session(
        self,
        *,
        session_id: str,
        conversation_id: str | None,
        turn_index: int,
        started_at_ms: int,
    ) -> ConversationContext | None:
        self._ensure_conversation_runtime_fields()
        self._bind_session_to_conversation(
            session_id=session_id,
            conversation_id=conversation_id,
            turn_index=turn_index,
        )
        active = self._active_conversation
        resolved_conversation_id = conversation_id or self._session_to_conversation.get(session_id)
        if active is not None and active.conversation_id == resolved_conversation_id:
            return active
        if resolved_conversation_id and getattr(
            getattr(self, "_config", None),
            "continuous_conversation_enabled",
            False,
        ):
            active = ConversationContext(
                conversation_id=resolved_conversation_id,
                started_at_ms=started_at_ms,
                last_activity_at_ms=started_at_ms,
                turn_count=max(1, turn_index),
            )
            self._active_conversation = active
            self._session_to_conversation[session_id] = active.conversation_id
            self._session_turn_indexes[session_id] = max(1, turn_index)
            return active
        return None

    def _ensure_conversation_runtime_fields(self) -> None:
        if not hasattr(self, "_session_to_conversation"):
            self._session_to_conversation = {}
        if not hasattr(self, "_session_turn_indexes"):
            self._session_turn_indexes = {}
        if not hasattr(self, "_active_conversation"):
            self._active_conversation = None
        if not hasattr(self, "_close_after_playback_sessions"):
            self._close_after_playback_sessions = set()
        if not hasattr(self, "_followup_after_playback_sessions"):
            self._followup_after_playback_sessions = set()
        if not hasattr(self, "_conversation_memory"):
            self._conversation_memory = ConversationMemory()
        if not hasattr(self, "_dialog_requests_by_session"):
            self._dialog_requests_by_session = {}
        if not hasattr(self, "_pending_tool_answer_requests"):
            self._pending_tool_answer_requests = {}

    def _handle_conversation_control_asr(
        self,
        *,
        asr: AsrTextEnvelope,
        conversation: ConversationContext | None,
    ) -> bool:
        if conversation is None or not self._config.continuous_conversation_enabled:
            return False
        clean_text = asr.text.strip()
        if clean_text and is_conversation_end_phrase(
            clean_text,
            phrases=self._config.continuous_end_phrases,
        ):
            conversation.closing = True
            self._publish_immediate_reply(
                session_id=asr.session_id,
                session_started_at_ms=asr.session_started_at_ms,
                text="好的，先这样。",
                conversation_id=conversation.conversation_id,
                turn_index=self._turn_index_for_session(asr.session_id, fallback=asr.turn_index),
            )
            return True
        if clean_text:
            return False

        conversation.no_speech_count += 1
        should_close = conversation.no_speech_count >= self._config.continuous_no_speech_limit
        if should_close:
            conversation.closing = True
        self._publish_immediate_reply(
            session_id=asr.session_id,
            session_started_at_ms=asr.session_started_at_ms,
            text="我先退下了。" if should_close else "我没听清，请再说一遍。",
            conversation_id=conversation.conversation_id,
            turn_index=self._turn_index_for_session(asr.session_id, fallback=asr.turn_index),
        )
        return True

    def _publish_immediate_reply(
        self,
        *,
        session_id: str,
        session_started_at_ms: int,
        text: str,
        conversation_id: str | None,
        turn_index: int,
    ) -> None:
        envelope = DialogReplyEnvelope(
            session_id=session_id,
            reply_text=text,
            created_at_ms=now_ms(),
            session_started_at_ms=session_started_at_ms,
            latency_ms=0,
            conversation_id=conversation_id,
            turn_index=turn_index,
        )
        self._process_dialog_reply(envelope, allow_immediate_speech=True, publish_to_topic=True)

    def _maybe_start_followup_after_playback(self, envelope: PlaybackStateEnvelope) -> bool:
        conversation = self._active_conversation
        conversation_id = envelope.conversation_id or self._session_to_conversation.get(envelope.session_id)
        if (
            conversation is None
            or conversation_id != conversation.conversation_id
            or not self._config.continuous_conversation_enabled
            or self._orchestrator.state is not AssistantState.SPEAKING
            or envelope.session_id not in self._followup_after_playback_sessions
        ):
            return False
        if envelope.session_id in self._close_after_playback_sessions:
            conversation.closing = True
        if self._conversation_should_close(conversation):
            self._dispatch_state(SessionEventType.PLAYBACK_COMPLETE, session_id=envelope.session_id)
            self._end_active_conversation()
            self._cleanup_session(envelope.session_id)
            return True

        next_session_id, turn_index = self._start_followup_turn(conversation)
        self._dispatch_state(
            SessionEventType.START_FOLLOWUP_LISTENING,
            session_id=next_session_id,
        )
        self._publish_capture_request(
            CaptureRequestEnvelope(
                session_id=next_session_id,
                created_at_ms=now_ms(),
                session_started_at_ms=conversation.started_at_ms,
                trigger="continuous_followup",
                language="auto",
                conversation_id=conversation.conversation_id,
                turn_index=turn_index,
            )
        )
        self._cleanup_session(envelope.session_id)
        return True

    def _conversation_should_close(self, conversation: ConversationContext) -> bool:
        if conversation.closing:
            return True
        if conversation.turn_count >= self._config.continuous_max_turns:
            return True
        elapsed_ms = now_ms() - conversation.started_at_ms
        return elapsed_ms >= self._config.continuous_max_seconds * 1000

    def _end_active_conversation(self) -> None:
        if self._active_conversation is None:
            return
        conversation_id = self._active_conversation.conversation_id
        self._conversation_memory.clear(conversation_id)
        self._active_conversation = None
        self._session_to_conversation = {
            session_id: value
            for session_id, value in self._session_to_conversation.items()
            if value != conversation_id
        }
        self._session_turn_indexes = {
            session_id: turn_index
            for session_id, turn_index in self._session_turn_indexes.items()
            if session_id in self._session_to_conversation
        }

    def _conversation_id_for_session(self, session_id: str) -> str | None:
        return self._session_to_conversation.get(session_id)

    def _turn_index_for_session(self, session_id: str, *, fallback: int = 1) -> int:
        return self._session_turn_indexes.get(session_id, fallback)

    def _mark_followup_after_playback(self, session_id: str) -> None:
        self._ensure_conversation_runtime_fields()
        self._followup_after_playback_sessions.add(session_id)

    def _mark_close_after_playback(self, session_id: str) -> None:
        self._ensure_conversation_runtime_fields()
        self._close_after_playback_sessions.add(session_id)

    @staticmethod
    def _actions_start_focus_session(actions: list[dict[str, object]]) -> bool:
        return any(action.get("name") == "start_focus_session" for action in actions)

    def _cleanup_session(self, session_id: str) -> None:
        self._session_to_conversation.pop(session_id, None)
        self._session_turn_indexes.pop(session_id, None)
        self._dialog_requests_by_session.pop(session_id, None)
        self._pending_tool_answer_requests.pop(session_id, None)
        self._close_after_playback_sessions.discard(session_id)
        self._followup_after_playback_sessions.discard(session_id)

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
