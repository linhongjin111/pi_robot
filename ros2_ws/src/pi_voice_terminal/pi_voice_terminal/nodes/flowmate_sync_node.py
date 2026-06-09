from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Any

import httpx
from std_msgs.msg import String

from ._ros import Node, rclpy, require_rclpy
from ..core.config import EndpointConfig
from ..core.envelopes import FocusEventEnvelope
from ..core.topics import ASSISTANT_FOCUS_EVENT_TOPIC


FINISHED_EVENT_TYPES = {"finished", "stopped"}


def ms_to_iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).isoformat()


def focus_event_to_flowmate_payload(
    event: FocusEventEnvelope,
    *,
    device_id: str,
    user_id: int,
) -> dict[str, object] | None:
    if event.event_type not in FINISHED_EVENT_TYPES:
        return None
    if not event.focus_session_id or event.score is None:
        return None

    ended_at_ms = event.ended_at_ms or event.created_at_ms
    if event.started_at_ms is None or ended_at_ms <= 0:
        return None

    return {
        "deviceId": device_id,
        "userId": user_id,
        "focusSessionId": event.focus_session_id,
        "score": event.score,
        "startedAt": ms_to_iso(event.started_at_ms),
        "endedAt": ms_to_iso(ended_at_ms),
        "effectiveSeconds": event.effective_seconds,
        "targetMinutes": event.target_minutes,
        "awayCount": event.away_count,
        "unstableCount": event.unstable_count,
        "phoneMissingCount": event.phone_missing_count,
    }


@dataclass(frozen=True)
class FlowMateSyncClient:
    base_url: str
    device_token: str
    timeout_seconds: float = 5.0

    def post_focus_session(self, payload: dict[str, object]) -> dict[str, Any]:
        with httpx.Client(base_url=self.base_url, timeout=self.timeout_seconds) as client:
            response = client.post(
                "/api/device/focus-sessions",
                headers={"X-Device-Token": self.device_token},
                json=payload,
            )
            response.raise_for_status()
            data = response.json()
            return data if isinstance(data, dict) else {}


class JsonlRetryQueue:
    def __init__(self, path: str) -> None:
        self._path = Path(path)

    def append(self, payload: dict[str, object]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False) + "\n")

    def drain(self) -> list[dict[str, object]]:
        if not self._path.exists():
            return []

        payloads: list[dict[str, object]] = []
        with self._path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(item, dict):
                    payloads.append(item)
        self._path.unlink(missing_ok=True)
        return payloads

    def replace(self, payloads: list[dict[str, object]]) -> None:
        if not payloads:
            self._path.unlink(missing_ok=True)
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._path.open("w", encoding="utf-8") as handle:
            for payload in payloads:
                handle.write(json.dumps(payload, ensure_ascii=False) + "\n")


class FlowMateSyncNode(Node):
    def __init__(self) -> None:
        super().__init__("flowmate_sync_node")
        self._config = EndpointConfig.from_env()
        self._queue = JsonlRetryQueue(self._config.flowmate_pending_queue_path)
        self._queue_lock = Lock()
        self._client: FlowMateSyncClient | None = None

        if self._config.flowmate_base_url and self._config.flowmate_device_token:
            self._client = FlowMateSyncClient(
                base_url=self._config.flowmate_base_url,
                device_token=self._config.flowmate_device_token,
                timeout_seconds=self._config.flowmate_timeout_seconds,
            )
        else:
            self.get_logger().warning(
                "FlowMate sync is enabled but FLOWMATE_BASE_URL or FLOWMATE_DEVICE_TOKEN is empty."
            )

        self._subscription = self.create_subscription(
            String, ASSISTANT_FOCUS_EVENT_TOPIC, self._handle_focus_event, 10
        )
        self._retry_timer = self.create_timer(30.0, self._retry_pending)
        self._retry_pending()
        self.get_logger().info("flowmate_sync_node started.")

    def _handle_focus_event(self, msg: String) -> None:
        event = FocusEventEnvelope.from_json(msg.data)
        payload = focus_event_to_flowmate_payload(
            event,
            device_id=self._config.flowmate_device_id,
            user_id=self._config.flowmate_user_id,
        )
        if payload is None:
            return
        self.get_logger().info(
            "FlowMate focus session sync requested: "
            f"id={payload.get('focusSessionId', '')} score={payload.get('score', '')}"
        )
        self._sync_or_enqueue(payload)

    def _sync_or_enqueue(self, payload: dict[str, object]) -> bool:
        if self._client is None:
            with self._queue_lock:
                self._queue.append(payload)
            self.get_logger().warning(
                "FlowMate focus session sync queued because client is not configured: "
                f"id={payload.get('focusSessionId', '')}"
            )
            return False

        try:
            self._client.post_focus_session(payload)
        except (httpx.HTTPError, OSError, ValueError) as exc:
            with self._queue_lock:
                self._queue.append(payload)
            self.get_logger().warning(
                f"FlowMate focus session sync failed and was queued: {exc}"
            )
            return False

        self.get_logger().info(
            "FlowMate focus session synced: "
            f"id={payload.get('focusSessionId', '')} score={payload.get('score', '')}"
        )
        self._retry_pending()
        return True

    def _retry_pending(self) -> None:
        if self._client is None:
            return

        with self._queue_lock:
            pending = self._queue.drain()
            if not pending:
                return

            remaining: list[dict[str, object]] = []
            for payload in pending:
                try:
                    self._client.post_focus_session(payload)
                except (httpx.HTTPError, OSError, ValueError) as exc:
                    remaining.append(payload)
                    self.get_logger().warning(f"FlowMate pending sync retry failed: {exc}")
            self._queue.replace(remaining)


def main(args: list[str] | None = None) -> None:
    require_rclpy()
    rclpy.init(args=args)
    node = FlowMateSyncNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()
