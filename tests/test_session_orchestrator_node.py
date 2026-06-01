import sys
import types

from pi_voice_terminal.core.envelopes import (
    ActionResultEnvelope,
    AsrTextEnvelope,
    AssistantStateEnvelope,
    DialogChunkEnvelope,
    DialogReplyEnvelope,
    PlaybackStateEnvelope,
    ToolCallEnvelope,
    TtsRequestEnvelope,
)
from pi_voice_terminal.core.session_orchestrator import SessionOrchestrator
from pi_voice_terminal.core.state_machine import AssistantState, SessionEventType


def test_asr_error_while_listening_recovers_to_idle_after_error_prompt() -> None:
    _install_ros_message_stubs()

    from pi_voice_terminal.nodes.session_orchestrator_node import SessionOrchestratorNode

    node = object.__new__(SessionOrchestratorNode)
    node._orchestrator = SessionOrchestrator(llm_router=object())
    node._orchestrator.dispatch(SessionEventType.START_LISTENING, session_id="s1")
    node._pending_spoken_reply = {}
    node._streaming_sessions = set()
    node._ignored_dialog_publications = set()
    node._state_publisher = _Publisher()
    node._dialog_publisher = _Publisher()
    node._tts_request_publisher = _Publisher()
    node._tool_call_publisher = _Publisher()
    node.get_logger = lambda: _Logger()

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

    from pi_voice_terminal.nodes.session_orchestrator_node import SessionOrchestratorNode

    node = object.__new__(SessionOrchestratorNode)
    node._orchestrator = SessionOrchestrator(llm_router=object())
    node._orchestrator.dispatch(SessionEventType.START_LISTENING, session_id="s1")
    node._orchestrator.dispatch(SessionEventType.END_OF_SPEECH, session_id="s1")
    node._orchestrator.dispatch(SessionEventType.START_ASR, session_id="s1")
    node._orchestrator.dispatch(SessionEventType.ASR_COMPLETE, session_id="s1")
    node._pending_spoken_reply = {}
    node._streaming_sessions = set()
    node._suppress_action_success_reply_sessions = set()
    node._ignored_dialog_publications = set()
    node._state_publisher = _Publisher()
    node._dialog_publisher = _Publisher()
    node._tts_request_publisher = _Publisher()
    node._tool_call_publisher = _Publisher()
    node.get_logger = lambda: _Logger()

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
    assert node._pending_spoken_reply == {}
    assert node._suppress_action_success_reply_sessions == set()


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
    def warning(self, message: str) -> None:
        self.last_warning = message

    def debug(self, message: str) -> None:
        self.last_debug = message
