import sys
import types
from threading import Lock

from pi_voice_terminal.core.envelopes import CaptureRequestEnvelope, TtsRequestEnvelope


def test_wake_ack_tts_carries_conversation_context_and_uses_real_waiter(monkeypatch) -> None:
    _install_ros_message_stubs()

    from pi_voice_terminal.nodes.audio_frontend_node import AudioFrontendNode

    sleeps: list[float] = []
    node = object.__new__(AudioFrontendNode)
    node._config = type(
        "Config",
        (),
        {
            "wake_word_ack_audio_path": "",
        },
    )()
    node._tts_request_publisher = _Publisher()
    node._playback_waiters = {}
    node._playback_waiters_lock = Lock()
    node.get_logger = lambda: _Logger()

    monkeypatch.setattr(
        "pi_voice_terminal.nodes.audio_frontend_node.sleep",
        lambda seconds: sleeps.append(seconds),
    )

    node._play_wake_ack_and_wait(
        CaptureRequestEnvelope(
            session_id="s1",
            created_at_ms=10,
            session_started_at_ms=1,
            trigger="wake_word_template_kws",
            wake_ack_text="我在，请讲",
            conversation_id="c1",
            turn_index=1,
        )
    )

    request = TtsRequestEnvelope.from_json(node._tts_request_publisher.messages[0].data)

    assert request.conversation_id == "c1"
    assert request.turn_index == 1
    assert node._playback_waiters == {}
    assert sleeps == [0.25]


def test_wake_ack_timeout_is_not_shorter_than_playback_margin() -> None:
    _install_ros_message_stubs()

    from pi_voice_terminal.nodes.audio_frontend_node import AudioFrontendNode

    node = object.__new__(AudioFrontendNode)
    node._config = type("Config", (), {"wake_word_ack_audio_path": ""})()

    assert node._wake_ack_playback_timeout_s("我在，请讲") >= 2.5


def test_voice_segment_rejects_short_noise() -> None:
    _install_ros_message_stubs()

    from pi_voice_terminal.nodes.audio_frontend_node import AudioFrontendNode

    node = object.__new__(AudioFrontendNode)
    node._min_voiced_windows = 15
    node._min_voice_ratio = 0.12

    assert not node._voice_segment_is_acceptable(voiced_windows=2, total_windows=20)


def test_voice_segment_accepts_sustained_speech() -> None:
    _install_ros_message_stubs()

    from pi_voice_terminal.nodes.audio_frontend_node import AudioFrontendNode

    node = object.__new__(AudioFrontendNode)
    node._min_voiced_windows = 15
    node._min_voice_ratio = 0.12

    assert node._voice_segment_is_acceptable(voiced_windows=15, total_windows=40)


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
                pass

        std_srvs_srv.Trigger = Trigger
        sys.modules["std_srvs"] = std_srvs
        sys.modules["std_srvs.srv"] = std_srvs_srv


class _Publisher:
    def __init__(self) -> None:
        self.messages = []

    def publish(self, msg) -> None:
        self.messages.append(msg)


class _Logger:
    def warning(self, message: str) -> None:
        self.last_warning = message
