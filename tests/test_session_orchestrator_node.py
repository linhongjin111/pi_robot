import sys
import types

from pi_voice_terminal.core.envelopes import (
    ActionResultEnvelope,
    AsrTextEnvelope,
    AssistantStateEnvelope,
    CaptureRequestEnvelope,
    DialogChunkEnvelope,
    DialogRequestEnvelope,
    DialogReplyEnvelope,
    PlaybackStateEnvelope,
    ToolCallEnvelope,
    TtsRequestEnvelope,
    now_ms,
)
from pi_voice_terminal.core.contracts import DialogReply
from pi_voice_terminal.core.session_orchestrator import SessionOrchestrator
from pi_voice_terminal.core.state_machine import AssistantState, SessionEventType


def test_asr_error_while_listening_recovers_to_idle_after_error_prompt() -> None:
    _install_ros_message_stubs()

    node = _build_test_node()
    node._orchestrator.dispatch(SessionEventType.START_LISTENING, session_id="s1")

    node._handle_asr_text(
        _Msg(
            AsrTextEnvelope(
                session_id="s1",
                text="",
                created_at_ms=10,
                session_started_at_ms=1,
                latency_ms=0,
                source_file="",
                language="zh",
                error="capture failed",
                trigger="wake_word_detected",
            ).to_json()
        )
    )

    assert node._orchestrator.state is AssistantState.SPEAKING
    assert node._tts_request_publisher.messages
    reasons = [
        AssistantStateEnvelope.from_json(message.data).reason
        for message in node._state_publisher.messages
    ]
    assert reasons == ["end_of_speech", "start_asr", "asr_complete", "dialog_ready"]

    node._handle_playback_state(
        _Msg(
            PlaybackStateEnvelope(
                session_id="s1",
                state="completed",
                created_at_ms=20,
                session_started_at_ms=1,
                latency_ms=0,
            ).to_json()
        )
    )

    assert node._orchestrator.state is AssistantState.IDLE


def test_streaming_tool_reply_suppresses_duplicate_success_speech() -> None:
    _install_ros_message_stubs()

    node = _build_test_node()
    node._orchestrator.dispatch(SessionEventType.START_LISTENING, session_id="s1")
    node._orchestrator.dispatch(SessionEventType.END_OF_SPEECH, session_id="s1")
    node._orchestrator.dispatch(SessionEventType.START_ASR, session_id="s1")
    node._orchestrator.dispatch(SessionEventType.ASR_COMPLETE, session_id="s1")

    node._handle_dialog_chunk(
        _Msg(
            DialogChunkEnvelope(
                session_id="s1",
                text="喜欢吃苹果。",
                created_at_ms=10,
                session_started_at_ms=1,
                chunk_index=1,
                is_final_chunk=False,
            ).to_json()
        )
    )
    node._handle_dialog_reply(
        _Msg(
            DialogReplyEnvelope(
                session_id="s1",
                reply_text="喜欢吃苹果，我点头表示喜欢。",
                created_at_ms=20,
                session_started_at_ms=1,
                latency_ms=100,
                actions=[{"name": "servo_nod", "arguments": {"count": 2}}],
            ).to_json()
        )
    )
    node._handle_action_result(
        _Msg(
            ActionResultEnvelope(
                session_id="s1",
                created_at_ms=30,
                session_started_at_ms=1,
                latency_ms=5,
                ok=True,
                receipts=[{"ok": True, "name": "servo_nod", "latency_ms": 5, "message": "ok"}],
            ).to_json()
        )
    )

    tts_requests = [
        TtsRequestEnvelope.from_json(message.data)
        for message in node._tts_request_publisher.messages
    ]
    tool_call = ToolCallEnvelope.from_json(node._tool_call_publisher.messages[0].data)

    assert [request.text for request in tts_requests] == ["喜欢吃苹果。", ""]
    assert tts_requests[-1].is_final_chunk is True
    assert tool_call.actions == [{"name": "servo_nod", "arguments": {"count": 2}}]
    assert len(tts_requests) == 2


def test_non_streaming_reply_speaks_answer_and_executes_action_without_success_speech() -> None:
    _install_ros_message_stubs()

    node = _build_test_node()
    node._orchestrator.dispatch(SessionEventType.START_LISTENING, session_id="s1")
    node._orchestrator.dispatch(SessionEventType.END_OF_SPEECH, session_id="s1")
    node._orchestrator.dispatch(SessionEventType.START_ASR, session_id="s1")
    node._orchestrator.dispatch(SessionEventType.ASR_COMPLETE, session_id="s1")

    node._handle_dialog_reply(
        _Msg(
            DialogReplyEnvelope(
                session_id="s1",
                reply_text="我喜欢苹果，清甜又脆。",
                created_at_ms=20,
                session_started_at_ms=1,
                latency_ms=100,
                actions=[{"name": "servo_nod", "arguments": {"count": 2}}],
            ).to_json()
        )
    )
    node._handle_action_result(
        _Msg(
            ActionResultEnvelope(
                session_id="s1",
                created_at_ms=30,
                session_started_at_ms=1,
                latency_ms=5,
                ok=True,
                receipts=[{"ok": True, "name": "servo_nod", "latency_ms": 5, "message": "ok"}],
            ).to_json()
        )
    )

    tts_requests = [
        TtsRequestEnvelope.from_json(message.data)
        for message in node._tts_request_publisher.messages
    ]
    tool_call = ToolCallEnvelope.from_json(node._tool_call_publisher.messages[0].data)

    assert [request.text for request in tts_requests] == ["我喜欢苹果，清甜又脆。"]
    assert tts_requests[0].is_final_chunk is True
    assert tool_call.actions == [{"name": "servo_nod", "arguments": {"count": 2}}]


def test_tool_only_reply_executes_tool_then_requests_final_answer() -> None:
    _install_ros_message_stubs()

    node = _build_test_node()
    node._orchestrator.dispatch(SessionEventType.START_LISTENING, session_id="s1")
    node._orchestrator.dispatch(SessionEventType.END_OF_SPEECH, session_id="s1")
    node._orchestrator.dispatch(SessionEventType.START_ASR, session_id="s1")
    node._orchestrator.dispatch(SessionEventType.ASR_COMPLETE, session_id="s1")
    original_request = DialogRequestEnvelope(
        session_id="s1",
        text="你喜欢吃苹果吗",
        created_at_ms=10,
        session_started_at_ms=1,
        route_type="llm_stream",
        gateway_message="你喜欢吃苹果吗",
        idle_after_content_ms=600,
        conversation_id="c1",
        turn_index=1,
    )
    node._dialog_requests_by_session["s1"] = original_request

    node._handle_dialog_reply(
        _Msg(
            DialogReplyEnvelope(
                session_id="s1",
                reply_text="",
                created_at_ms=20,
                session_started_at_ms=1,
                latency_ms=100,
                actions=[{"name": "servo_nod", "arguments": {"count": 1}}],
            ).to_json()
        )
    )

    tool_call = ToolCallEnvelope.from_json(node._tool_call_publisher.messages[0].data)

    assert tool_call.actions == [{"name": "servo_nod", "arguments": {"count": 1}}]
    assert node._tts_request_publisher.messages == []

    node._handle_action_result(
        _Msg(
            ActionResultEnvelope(
                session_id="s1",
                created_at_ms=30,
                session_started_at_ms=1,
                latency_ms=5,
                ok=True,
                receipts=[{"ok": True, "name": "servo_nod", "latency_ms": 5, "message": "ok"}],
            ).to_json()
        )
    )

    followup = DialogRequestEnvelope.from_json(node._dialog_request_publisher.messages[-1].data)

    assert followup.allow_tools is False
    assert followup.text == "你喜欢吃苹果吗"
    assert followup.route_type == "llm_stream"
    assert "servo_nod: 成功，ok，耗时 5ms" in followup.gateway_message
    assert "用户原话：你喜欢吃苹果吗" in followup.gateway_message

    node._handle_dialog_reply(
        _Msg(
            DialogReplyEnvelope(
                session_id="s1",
                reply_text="我喜欢吃苹果，清甜又脆。",
                created_at_ms=40,
                session_started_at_ms=1,
                latency_ms=100,
                actions=[],
                conversation_id="c1",
                turn_index=1,
            ).to_json()
        )
    )

    tts_requests = [
        TtsRequestEnvelope.from_json(message.data)
        for message in node._tts_request_publisher.messages
    ]

    assert [request.text for request in tts_requests] == ["我喜欢吃苹果，清甜又脆。"]


def test_playback_complete_starts_continuous_followup_capture() -> None:
    _install_ros_message_stubs()

    node = _build_test_node()
    started_at_ms = now_ms()
    node._orchestrator.dispatch(SessionEventType.START_LISTENING, session_id="s1")
    conversation = node._start_conversation(session_id="s1", started_at_ms=started_at_ms)
    node._orchestrator.dispatch(SessionEventType.END_OF_SPEECH, session_id="s1")
    node._orchestrator.dispatch(SessionEventType.START_ASR, session_id="s1")
    node._orchestrator.dispatch(SessionEventType.ASR_COMPLETE, session_id="s1")
    node._orchestrator.dispatch(
        SessionEventType.DIALOG_READY,
        session_id="s1",
        payload=DialogReply(reply_text="你好", session_id="s1"),
    )
    node._mark_followup_after_playback("s1")

    node._handle_playback_state(
        _Msg(
            PlaybackStateEnvelope(
                session_id="s1",
                state="completed",
                created_at_ms=20,
                session_started_at_ms=started_at_ms,
                latency_ms=0,
                conversation_id=conversation.conversation_id,
                turn_index=1,
            ).to_json()
        )
    )

    assert node._orchestrator.state is AssistantState.LISTENING
    request = CaptureRequestEnvelope.from_json(node._capture_request_publisher.messages[-1].data)
    assert request.trigger == "continuous_followup"
    assert request.conversation_id == conversation.conversation_id
    assert request.turn_index == 2
    assert request.wake_ack_text is None


def test_start_focus_session_closes_conversation_after_reply_playback() -> None:
    _install_ros_message_stubs()

    node = _build_test_node()
    started_at_ms = now_ms()
    node._orchestrator.dispatch(SessionEventType.START_LISTENING, session_id="s1")
    conversation = node._start_conversation(session_id="s1", started_at_ms=started_at_ms)
    node._orchestrator.dispatch(SessionEventType.END_OF_SPEECH, session_id="s1")
    node._orchestrator.dispatch(SessionEventType.START_ASR, session_id="s1")
    node._orchestrator.dispatch(SessionEventType.ASR_COMPLETE, session_id="s1")

    node._handle_dialog_reply(
        _Msg(
            DialogReplyEnvelope(
                session_id="s1",
                reply_text="好的，开始专注。",
                created_at_ms=20,
                session_started_at_ms=started_at_ms,
                latency_ms=100,
                actions=[
                    {
                        "name": "start_focus_session",
                        "arguments": {"duration_minutes": 25, "mode": "pomodoro"},
                    }
                ],
                conversation_id=conversation.conversation_id,
                turn_index=1,
            ).to_json()
        )
    )

    assert "s1" in node._close_after_playback_sessions
    assert "s1" in node._followup_after_playback_sessions
    assert node._orchestrator.state is AssistantState.SPEAKING

    node._handle_playback_state(
        _Msg(
            PlaybackStateEnvelope(
                session_id="s1",
                state="completed",
                created_at_ms=30,
                session_started_at_ms=started_at_ms,
                latency_ms=0,
                conversation_id=conversation.conversation_id,
                turn_index=1,
            ).to_json()
        )
    )

    assert node._orchestrator.state is AssistantState.IDLE
    assert node._active_conversation is None
    assert node._capture_request_publisher.messages == []


def test_wake_ack_playback_complete_does_not_start_followup_capture() -> None:
    _install_ros_message_stubs()

    node = _build_test_node()
    started_at_ms = now_ms()
    node._orchestrator.dispatch(SessionEventType.START_LISTENING, session_id="s1")
    conversation = node._start_conversation(session_id="s1", started_at_ms=started_at_ms)

    node._handle_playback_state(
        _Msg(
            PlaybackStateEnvelope(
                session_id="s1",
                state="completed",
                created_at_ms=20,
                session_started_at_ms=started_at_ms,
                latency_ms=0,
                conversation_id=conversation.conversation_id,
                turn_index=1,
            ).to_json()
        )
    )

    assert node._orchestrator.state is AssistantState.LISTENING
    assert node._capture_request_publisher.messages == []


def test_end_phrase_closes_conversation_after_reply_playback() -> None:
    _install_ros_message_stubs()

    node = _build_test_node()
    node._orchestrator.dispatch(SessionEventType.START_LISTENING, session_id="s1")
    conversation = node._start_conversation(session_id="s1", started_at_ms=1)

    node._handle_asr_text(
        _Msg(
            AsrTextEnvelope(
                session_id="s1",
                text="先这样",
                created_at_ms=10,
                session_started_at_ms=1,
                latency_ms=0,
                source_file="",
                language="zh",
                trigger="continuous_followup",
                conversation_id=conversation.conversation_id,
                turn_index=1,
            ).to_json()
        )
    )

    tts = TtsRequestEnvelope.from_json(node._tts_request_publisher.messages[-1].data)
    assert tts.text == "好的，先这样。"
    assert node._active_conversation.closing is True

    node._handle_playback_state(
        _Msg(
            PlaybackStateEnvelope(
                session_id="s1",
                state="completed",
                created_at_ms=20,
                session_started_at_ms=1,
                latency_ms=0,
                conversation_id=conversation.conversation_id,
                turn_index=1,
            ).to_json()
        )
    )

    assert node._orchestrator.state is AssistantState.IDLE
    assert node._active_conversation is None


def test_dialog_request_includes_recent_conversation_context() -> None:
    _install_ros_message_stubs()

    node = _build_test_node()
    node._orchestrator.dispatch(SessionEventType.START_LISTENING, session_id="s1")
    conversation = node._start_conversation(session_id="s1", started_at_ms=1)
    node._conversation_memory.append(
        conversation_id=conversation.conversation_id,
        role="user",
        text="我想学线代",
        session_id="old-user",
        created_at_ms=2,
    )
    node._conversation_memory.append(
        conversation_id=conversation.conversation_id,
        role="assistant",
        text="可以，从矩阵开始。",
        session_id="old-assistant",
        created_at_ms=3,
    )

    node._handle_asr_text(
        _Msg(
            AsrTextEnvelope(
                session_id="s1",
                text="那先学哪一章",
                created_at_ms=10,
                session_started_at_ms=1,
                latency_ms=0,
                source_file="",
                language="zh",
                trigger="continuous_followup",
                conversation_id=conversation.conversation_id,
                turn_index=1,
            ).to_json()
        )
    )

    request = DialogRequestEnvelope.from_json(node._dialog_request_publisher.messages[-1].data)

    assert request.conversation_id == conversation.conversation_id
    assert request.context_messages == [
        {"role": "user", "content": "我想学线代"},
        {"role": "assistant", "content": "可以，从矩阵开始。"},
    ]


def _build_test_node():
    from pi_voice_terminal.nodes.session_orchestrator_node import SessionOrchestratorNode

    node = object.__new__(SessionOrchestratorNode)
    node._config = type(
        "Config",
        (),
        {
            "continuous_conversation_enabled": True,
            "continuous_no_speech_limit": 2,
            "continuous_end_phrases": ("先这样", "不用了", "结束对话"),
            "continuous_max_turns": 8,
            "continuous_max_seconds": 180,
            "continuous_followup_timeout_seconds": 6,
            "llm_history_max_turns": 6,
            "openclaw_idle_after_content_ms": 600,
        },
    )()
    node._orchestrator = SessionOrchestrator(llm_router=_FakeRouter())
    node._streaming_sessions = set()
    node._ignored_dialog_publications = set()
    node._active_conversation = None
    node._session_to_conversation = {}
    node._session_turn_indexes = {}
    from pi_voice_terminal.core.conversation import ConversationMemory

    node._conversation_memory = ConversationMemory()
    node._close_after_playback_sessions = set()
    node._followup_after_playback_sessions = set()
    node._dialog_requests_by_session = {}
    node._pending_tool_answer_requests = {}
    node._state_publisher = _Publisher()
    node._dialog_publisher = _Publisher()
    node._tts_request_publisher = _Publisher()
    node._tool_call_publisher = _Publisher()
    node._capture_request_publisher = _Publisher()
    node._dialog_request_publisher = _Publisher()
    node.get_logger = lambda: _Logger()
    return node


class _FakeRouter:
    def select_route(self, text: str, *, session_id: str):
        from pi_voice_terminal.core.clients import OpenClawChatRequest
        from pi_voice_terminal.core.llm_router import DialogRouteSelection

        return DialogRouteSelection(
            route_type="llm_stream",
            clean_text=text,
            gateway_request=OpenClawChatRequest(message=text, idle_after_content_ms=600),
        )


def _install_ros_message_stubs() -> None:
    if "std_msgs.msg" not in sys.modules:
        std_msgs = types.ModuleType("std_msgs")
        std_msgs_msg = types.ModuleType("std_msgs.msg")

        class String:
            def __init__(self, data: str = "") -> None:
                self.data = data

        std_msgs_msg.String = String
        sys.modules["std_msgs"] = std_msgs
        sys.modules["std_msgs.msg"] = std_msgs_msg

    if "std_srvs.srv" not in sys.modules:
        std_srvs = types.ModuleType("std_srvs")
        std_srvs_srv = types.ModuleType("std_srvs.srv")

        class Trigger:
            class Request:
                pass

            class Response:
                def __init__(self) -> None:
                    self.success = False
                    self.message = ""

        std_srvs_srv.Trigger = Trigger
        sys.modules["std_srvs"] = std_srvs
        sys.modules["std_srvs.srv"] = std_srvs_srv


class _Msg:
    def __init__(self, data: str) -> None:
        self.data = data


class _Publisher:
    def __init__(self) -> None:
        self.messages = []

    def publish(self, msg) -> None:
        self.messages.append(msg)


class _Logger:
    def info(self, message: str) -> None:
        self.last_info = message

    def warning(self, message: str) -> None:
        self.last_warning = message

    def debug(self, message: str) -> None:
        self.last_debug = message
