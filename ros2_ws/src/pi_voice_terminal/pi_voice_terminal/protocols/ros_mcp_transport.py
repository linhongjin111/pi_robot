from __future__ import annotations

import json
from threading import Event, Lock
from typing import Any

try:
    from std_msgs.msg import String
except ImportError:  # pragma: no cover - exercised only outside ROS2 environments.
    String = None  # type: ignore[assignment]

from ..core.topics import ASSISTANT_MCP_REQUEST_TOPIC, ASSISTANT_MCP_RESPONSE_TOPIC


class RosMcpTransport:
    def __init__(
        self,
        node: Any,
        *,
        request_topic: str = ASSISTANT_MCP_REQUEST_TOPIC,
        response_topic: str = ASSISTANT_MCP_RESPONSE_TOPIC,
    ) -> None:
        if String is None:
            raise RuntimeError("std_msgs is required for ROS-backed MCP transport")
        self._node = node
        self._lock = Lock()
        self._pending: dict[str, dict[str, Any]] = {}
        self._publisher = self._node.create_publisher(String, request_topic, 10)
        self._subscription = self._node.create_subscription(
            String,
            response_topic,
            self._handle_response,
            10,
        )

    def request(self, *, payload: dict[str, Any], timeout_ms: int) -> dict[str, Any]:
        request_id = payload.get("id")
        if request_id is None:
            raise ValueError("MCP request payload requires id")
        request_key = str(request_id)
        event = Event()
        with self._lock:
            self._pending[request_key] = {"event": event, "response": None}

        self._publisher.publish(String(data=json.dumps(payload, ensure_ascii=False)))
        if not event.wait(max(0.001, timeout_ms / 1000)):
            with self._lock:
                self._pending.pop(request_key, None)
            raise TimeoutError(f"Timed out waiting for MCP response {request_key}")

        with self._lock:
            entry = self._pending.pop(request_key, None)
        if entry is None or not isinstance(entry.get("response"), dict):
            raise RuntimeError(f"MCP response {request_key} was lost")
        return entry["response"]

    def _handle_response(self, msg: String) -> None:
        try:
            payload = json.loads(msg.data)
        except json.JSONDecodeError:
            return
        if not isinstance(payload, dict):
            return
        response_id = payload.get("id")
        if response_id is None:
            return
        with self._lock:
            entry = self._pending.get(str(response_id))
            if entry is None:
                return
            entry["response"] = payload
            event = entry.get("event")
        if isinstance(event, Event):
            event.set()
