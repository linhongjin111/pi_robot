from __future__ import annotations

import sys
import types
from dataclasses import dataclass
from threading import Event, Lock
from time import monotonic, sleep

from pi_voice_terminal.core.clients import PiperStreamEvent, PiperSynthesis
from pi_voice_terminal.core.envelopes import PlaybackStateEnvelope, TtsRequestEnvelope


def _install_ros_message_stubs() -> None:
    if "std_msgs" not in sys.modules:
        std_msgs = types.ModuleType("std_msgs")
        std_msgs_msg = types.ModuleType("std_msgs.msg")
        std_msgs_msg.String = type(
            "String",
            (),
            {"__init__": lambda self, data="": setattr(self, "data", data)},
        )
        sys.modules["std_msgs"] = std_msgs
        sys.modules["std_msgs.msg"] = std_msgs_msg
    if "std_srvs" not in sys.modules:
        std_srvs = types.ModuleType("std_srvs")
        std_srvs_srv = types.ModuleType("std_srvs.srv")
        std_srvs_srv.Trigger = type(
            "Trigger",
            (),
            {
                "Request": type("Request", (), {}),
                "Response": type("Response", (), {}),
            },
        )
        sys.modules["std_srvs"] = std_srvs
        sys.modules["std_srvs.srv"] = std_srvs_srv


class _FakeStdin:
    def __init__(self) -> None:
        self.data = bytearray()
        self.closed = False

    def write(self, data: bytes) -> None:
        self.data.extend(data)

    def flush(self) -> None:
        return None

    def close(self) -> None:
        self.closed = True


class _FakeProcess:
    def __init__(self) -> None:
        self.stdin = _FakeStdin()
        self.wait_calls = 0

    def wait(self, timeout: float | None = None) -> int:
        del timeout
        self.wait_calls += 1
        return 0

    def terminate(self) -> None:
        return None

    def kill(self) -> None:
        return None


class _FakePiperClient:
    def stream_synthesize(self, text: str, *, voice: str | None = None):
        del voice
        yield PiperStreamEvent(kind="start", sample_rate_hz=22050)
        yield PiperStreamEvent(kind="audio", audio=text.encode("utf-8"))
        yield PiperStreamEvent(kind="end")


class _FailingPrimaryClient:
    def stream_synthesize(self, text: str, *, voice: str | None = None):
        del text, voice
        raise RuntimeError("cloud tts unavailable")
        yield


class _PcmSynthesisClient:
    def stream_synthesize(self, text: str, *, voice: str | None = None):
        del text, voice
        raise RuntimeError("stream unavailable")
        yield

    def synthesize(self, text: str, *, voice: str | None = None):
        del voice
        return PiperSynthesis(audio=text.encode("utf-8"), content_type="audio/pcm")


class _FakePublisher:
    def __init__(self) -> None:
        self.states: list[PlaybackStateEnvelope] = []

    def publish(self, message) -> None:
        self.states.append(PlaybackStateEnvelope.from_json(message.data))


@dataclass
class _FakeConfig:
    playback_enabled: bool = True
    audio_playback_device: str = "default"
    qwen_tts_sample_rate_hz: int = 22050


def _wait_for(predicate, *, timeout_s: float = 2.0) -> None:
    deadline = monotonic() + timeout_s
    while monotonic() < deadline:
        if predicate():
            return
        sleep(0.01)
    assert predicate()


def test_streaming_tts_chunks_reuse_one_aplay_process(monkeypatch, tmp_path) -> None:
    _install_ros_message_stubs()
    from pi_voice_terminal.nodes import tts_bridge_node as module
    from pi_voice_terminal.nodes.tts_bridge_node import TtsBridgeNode

    processes: list[_FakeProcess] = []

    def fake_popen(*args, **kwargs):
        del args, kwargs
        process = _FakeProcess()
        processes.append(process)
        return process

    monkeypatch.setattr(module.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(module.subprocess, "Popen", fake_popen)

    node = object.__new__(TtsBridgeNode)
    node._config = _FakeConfig()
    node._client = _FakePiperClient()
    node._piper_client = node._client
    node._fallback_client = None
    node._publisher = _FakePublisher()
    node._output_dir = tmp_path
    node._stop_event = Event()
    node._playback_lock = Lock()
    node._playback_process = None
    node._continuous_playbacks = {}
    node._continuous_session_id = None
    node._streaming_sessions = {}
    node._streaming_sessions_lock = Lock()
    node._current_request = None
    node._playback_interrupted = Event()
    node._discarded_sessions = {}

    node._play_request(
        TtsRequestEnvelope(
            session_id="s1",
            text="第一句。",
            created_at_ms=1,
            session_started_at_ms=1,
            is_final_chunk=False,
        )
    )
    node._play_request(
        TtsRequestEnvelope(
            session_id="s1",
            text="第二句。",
            created_at_ms=2,
            session_started_at_ms=1,
            is_final_chunk=False,
        )
    )
    node._play_request(
        TtsRequestEnvelope(
            session_id="s1",
            text="",
            created_at_ms=3,
            session_started_at_ms=1,
            is_final_chunk=True,
        )
    )

    _wait_for(lambda: any(state.state == "completed" for state in node._publisher.states))

    assert len(processes) == 1
    assert processes[0].stdin.data == "第一句。第二句。".encode("utf-8")
    assert processes[0].stdin.closed is True
    assert processes[0].wait_calls == 1
    assert node._continuous_playbacks == {}
    assert node._continuous_session_id is None
    states = [(state.state, state.chunk_sequence) for state in node._publisher.states]
    assert states.count(("tts_task_started", 1)) == 1
    assert states.count(("tts_first_audio", 1)) == 1
    assert states.count(("playing", 1)) == 1
    assert states.count(("chunk_completed", 1)) == 1
    assert states.count(("tts_task_started", 2)) == 1
    assert states.count(("tts_first_audio", 2)) == 1
    assert states.count(("chunk_playing", 2)) == 1
    assert states.count(("chunk_completed", 2)) == 1
    assert states[-1] == ("completed", None)

    seq2_task_started_index = states.index(("tts_task_started", 2))
    seq1_completed_index = states.index(("chunk_completed", 1))
    assert seq2_task_started_index < seq1_completed_index


def test_tts_falls_back_to_piper_when_primary_fails_before_audio() -> None:
    _install_ros_message_stubs()
    from pi_voice_terminal.nodes.tts_bridge_node import TtsBridgeNode

    node = object.__new__(TtsBridgeNode)
    node._client = _FailingPrimaryClient()
    node._fallback_client = _FakePiperClient()
    node._piper_client = node._fallback_client
    warnings: list[str] = []
    node.get_logger = lambda: type("Logger", (), {"warning": lambda self, msg: warnings.append(msg)})()

    events = list(node._stream_synthesize_with_fallback("你好", voice=None))

    assert [provider for provider, _event in events] == ["fallback", "fallback", "fallback"]
    assert [event.kind for _provider, event in events] == ["start", "audio", "end"]
    assert "fallback to Piper" in warnings[0]
    assert isinstance(node._client, _FailingPrimaryClient)


def test_tts_request_can_play_prebuilt_wake_ack_audio(monkeypatch, tmp_path) -> None:
    _install_ros_message_stubs()
    from pi_voice_terminal.nodes import tts_bridge_node as module
    from pi_voice_terminal.nodes.tts_bridge_node import TtsBridgeNode

    processes: list[_FakeProcess] = []

    def fake_popen(*args, **kwargs):
        del args, kwargs
        process = _FakeProcess()
        processes.append(process)
        return process

    audio_path = tmp_path / "wake_ack.wav"
    audio_path.write_bytes(b"RIFFstub")
    monkeypatch.setattr(module.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(module.subprocess, "Popen", fake_popen)

    node = object.__new__(TtsBridgeNode)
    node._config = _FakeConfig()
    node._publisher = _FakePublisher()
    node._playback_lock = Lock()
    node._playback_process = None
    node._playback_interrupted = Event()
    node._current_request = None

    node._play_request(
        TtsRequestEnvelope(
            session_id="ack",
            text="我在，请讲",
            created_at_ms=1,
            session_started_at_ms=1,
            is_final_chunk=True,
            audio_path=str(audio_path),
        )
    )

    assert len(processes) == 1
    assert [state.state for state in node._publisher.states] == [
        "synthesized",
        "playing",
        "completed",
    ]
    assert all(state.audio_path == str(audio_path) for state in node._publisher.states)


def test_pcm_synthesis_fallback_uses_raw_aplay_format(monkeypatch, tmp_path) -> None:
    _install_ros_message_stubs()
    from pi_voice_terminal.nodes import tts_bridge_node as module
    from pi_voice_terminal.nodes.tts_bridge_node import TtsBridgeNode

    popen_args: list[list[str]] = []

    def fake_popen(args, **kwargs):
        del kwargs
        popen_args.append(list(args))
        return _FakeProcess()

    monkeypatch.setattr(module.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(module.subprocess, "Popen", fake_popen)

    warnings: list[str] = []
    node = object.__new__(TtsBridgeNode)
    node._config = _FakeConfig()
    node._client = _PcmSynthesisClient()
    node._fallback_client = None
    node._publisher = _FakePublisher()
    node._output_dir = tmp_path
    node._playback_lock = Lock()
    node._playback_process = None
    node._continuous_playbacks = {}
    node._continuous_session_id = None
    node._streaming_sessions = {}
    node._current_request = None
    node._playback_interrupted = Event()
    node._discarded_sessions = {}
    node.get_logger = lambda: type("Logger", (), {"warning": lambda self, msg: warnings.append(msg)})()

    node._play_request(
        TtsRequestEnvelope(
            session_id="pcm",
            text="好的。",
            created_at_ms=10,
            session_started_at_ms=1,
            is_final_chunk=True,
        )
    )

    audio_paths = [state.audio_path for state in node._publisher.states if state.audio_path]
    assert all(path and path.endswith(".s16le") for path in audio_paths)
    assert popen_args == [
        [
            "aplay",
            "-q",
            "-D",
            "default",
            "-t",
            "raw",
            "-f",
            "S16_LE",
            "-r",
            "22050",
            str(tmp_path / "pcm-10.s16le"),
        ]
    ]
    assert "fallback" in warnings[0]
