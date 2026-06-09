from __future__ import annotations

import json
import sys
import types

import pytest

from pi_voice_terminal.core.envelopes import FocusEventEnvelope


def _install_ros_message_stubs() -> None:
    if "std_msgs" in sys.modules:
        return
    std_msgs = types.ModuleType("std_msgs")
    std_msgs_msg = types.ModuleType("std_msgs.msg")
    std_msgs_msg.String = type(
        "String",
        (),
        {"__init__": lambda self, data="": setattr(self, "data", data)},
    )
    sys.modules["std_msgs"] = std_msgs
    sys.modules["std_msgs.msg"] = std_msgs_msg


def test_finished_focus_event_maps_to_flowmate_payload() -> None:
    _install_ros_message_stubs()
    from pi_voice_terminal.nodes.flowmate_sync_node import focus_event_to_flowmate_payload

    event = FocusEventEnvelope(
        focus_session_id="focus-1",
        event_type="finished",
        severity="info",
        message="done",
        created_at_ms=3000,
        score=86,
        started_at_ms=1000,
        ended_at_ms=3000,
        target_minutes=45,
        effective_seconds=2400,
        away_count=1,
        unstable_count=2,
        phone_missing_count=3,
    )

    payload = focus_event_to_flowmate_payload(event, device_id="pi-001", user_id=7)

    assert payload == {
        "deviceId": "pi-001",
        "userId": 7,
        "focusSessionId": "focus-1",
        "score": 86,
        "startedAt": "1970-01-01T00:00:01+00:00",
        "endedAt": "1970-01-01T00:00:03+00:00",
        "effectiveSeconds": 2400,
        "targetMinutes": 45,
        "awayCount": 1,
        "unstableCount": 2,
        "phoneMissingCount": 3,
    }


def test_non_finished_focus_event_is_not_uploaded() -> None:
    _install_ros_message_stubs()
    from pi_voice_terminal.nodes.flowmate_sync_node import focus_event_to_flowmate_payload

    event = FocusEventEnvelope(
        focus_session_id="focus-1",
        event_type="away",
        severity="critical",
        message="away",
        created_at_ms=3000,
        score=86,
        started_at_ms=1000,
    )

    assert focus_event_to_flowmate_payload(event, device_id="pi-001", user_id=1) is None


def test_jsonl_retry_queue_drain_and_replace(tmp_path) -> None:
    _install_ros_message_stubs()
    from pi_voice_terminal.nodes.flowmate_sync_node import JsonlRetryQueue

    queue_path = tmp_path / "flowmate_sync_pending.jsonl"
    queue = JsonlRetryQueue(str(queue_path))
    first = {"focusSessionId": "focus-1", "score": 90}
    second = {"focusSessionId": "focus-2", "score": 80}

    queue.append(first)
    queue.append(second)

    assert queue.drain() == [first, second]
    assert not queue_path.exists()

    queue.replace([second])

    assert json.loads(queue_path.read_text(encoding="utf-8").strip()) == second


def test_sync_or_enqueue_writes_failed_payload(tmp_path) -> None:
    _install_ros_message_stubs()
    from pi_voice_terminal.nodes.flowmate_sync_node import FlowMateSyncNode, JsonlRetryQueue

    class FailingClient:
        def post_focus_session(self, payload):
            raise OSError("network down")

    warnings: list[str] = []
    node = object.__new__(FlowMateSyncNode)
    node._client = FailingClient()
    node._queue = JsonlRetryQueue(str(tmp_path / "pending.jsonl"))
    node._queue_lock = __import__("threading").Lock()
    node.get_logger = lambda: type(
        "Logger",
        (),
        {"warning": lambda self, msg: warnings.append(msg), "info": lambda self, msg: None},
    )()

    payload = {"focusSessionId": "focus-1", "score": 90}

    assert node._sync_or_enqueue(payload) is False
    assert node._queue.drain() == [payload]
    assert warnings


def test_sync_or_enqueue_logs_when_client_is_not_configured(tmp_path) -> None:
    _install_ros_message_stubs()
    from pi_voice_terminal.nodes.flowmate_sync_node import FlowMateSyncNode, JsonlRetryQueue

    warnings: list[str] = []
    node = object.__new__(FlowMateSyncNode)
    node._client = None
    node._queue = JsonlRetryQueue(str(tmp_path / "pending.jsonl"))
    node._queue_lock = __import__("threading").Lock()
    node.get_logger = lambda: type(
        "Logger",
        (),
        {"warning": lambda self, msg: warnings.append(msg), "info": lambda self, msg: None},
    )()

    payload = {"focusSessionId": "focus-1", "score": 90}

    assert node._sync_or_enqueue(payload) is False
    assert node._queue.drain() == [payload]
    assert "client is not configured" in warnings[0]


def test_flowmate_sync_client_posts_device_token_header() -> None:
    _install_ros_message_stubs()
    httpx = pytest.importorskip("httpx")
    from pi_voice_terminal.nodes.flowmate_sync_node import FlowMateSyncClient

    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json={"success": True, "created": True})

    transport = httpx.MockTransport(handler)
    original_client = httpx.Client

    def client_factory(*args, **kwargs):
        kwargs["transport"] = transport
        return original_client(*args, **kwargs)

    httpx.Client = client_factory
    try:
        client = FlowMateSyncClient(
            base_url="http://flowmate.local",
            device_token="secret",
            timeout_seconds=5,
        )
        assert client.post_focus_session({"focusSessionId": "focus-1"})["success"] is True
    finally:
        httpx.Client = original_client

    assert requests[0].url.path == "/api/device/focus-sessions"
    assert requests[0].headers["X-Device-Token"] == "secret"
