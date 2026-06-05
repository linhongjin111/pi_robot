from __future__ import annotations

import json
from threading import Event, Lock
from typing import Any, Callable, Iterator, Protocol
from uuid import uuid4

from ..core.clients import OpenClawChatResult, OpenClawStreamEvent
from .base import (
    ChatConnector,
    ConnectorErrorCode,
    ProtocolConnectorError,
    build_final_stream_event,
    normalize_transport_error,
    result_from_payload,
)


class MqttRpcTransport(Protocol):
    def request(self, *, topic: str, payload: dict[str, Any], timeout_ms: int) -> dict[str, Any]: ...


class CallbackMqttTransport:
    def __init__(self, handler: Callable[[str, dict[str, Any], int], dict[str, Any]]) -> None:
        self._handler = handler

    def request(self, *, topic: str, payload: dict[str, Any], timeout_ms: int) -> dict[str, Any]:
        return self._handler(topic, payload, timeout_ms)


class PahoMqttTransport:
    def __init__(
        self,
        *,
        host: str,
        port: int,
        response_topic: str,
        username: str | None = None,
        password: str | None = None,
        client_id: str | None = None,
        keepalive_seconds: int = 30,
    ) -> None:
        try:
            import paho.mqtt.client as mqtt  # type: ignore[import-not-found]
        except ImportError as exc:  # pragma: no cover - depends on optional runtime package.
            raise RuntimeError("paho-mqtt is required for MQTT runtime transport") from exc

        self._response_topic = response_topic
        self._lock = Lock()
        self._pending: dict[str, dict[str, Any]] = {}
        self._client = mqtt.Client(client_id=client_id or f"pi-voice-terminal-{uuid4().hex[:8]}")
        if username or password:
            self._client.username_pw_set(username=username, password=password)
        self._client.on_message = self._on_message
        self._client.connect(host, port, keepalive_seconds)
        self._client.subscribe(self._response_topic)
        self._client.loop_start()

    def request(self, *, topic: str, payload: dict[str, Any], timeout_ms: int) -> dict[str, Any]:
        request_id = payload.get("id")
        if not isinstance(request_id, str) or not request_id.strip():
            raise ValueError("MQTT request payload requires string id")
        event = Event()
        with self._lock:
            self._pending[request_id] = {"event": event, "response": None}
        publish_payload = dict(payload)
        publish_payload.setdefault("reply_topic", self._response_topic)
        result = self._client.publish(topic, json.dumps(publish_payload, ensure_ascii=False))
        if hasattr(result, "rc") and int(result.rc) != 0:
            with self._lock:
                self._pending.pop(request_id, None)
            raise ConnectionError(f"MQTT publish failed with rc={int(result.rc)}")
        if not event.wait(max(0.001, timeout_ms / 1000)):
            with self._lock:
                self._pending.pop(request_id, None)
            raise TimeoutError(f"Timed out waiting for MQTT response {request_id}")
        with self._lock:
            entry = self._pending.pop(request_id, None)
        if entry is None or not isinstance(entry.get("response"), dict):
            raise RuntimeError(f"MQTT response {request_id} was lost")
        return entry["response"]

    def close(self) -> None:
        self._client.loop_stop()
        self._client.disconnect()

    def _on_message(self, client, userdata, msg) -> None:  # pragma: no cover - callback glue.
        del client, userdata
        try:
            payload = json.loads(msg.payload.decode("utf-8"))
        except Exception:
            return
        if not isinstance(payload, dict):
            return
        response_id = payload.get("id")
        if not isinstance(response_id, str):
            return
        with self._lock:
            entry = self._pending.get(response_id)
            if entry is None:
                return
            entry["response"] = payload
            event = entry.get("event")
        if isinstance(event, Event):
            event.set()


class PahoMqttBridgeServer:
    def __init__(
        self,
        *,
        host: str,
        port: int,
        request_topic: str,
        response_topic: str,
        handler: Callable[[dict[str, Any]], dict[str, Any]],
        username: str | None = None,
        password: str | None = None,
        client_id: str | None = None,
        keepalive_seconds: int = 30,
    ) -> None:
        try:
            import paho.mqtt.client as mqtt  # type: ignore[import-not-found]
        except ImportError as exc:  # pragma: no cover - depends on optional runtime package.
            raise RuntimeError("paho-mqtt is required for MQTT runtime bridge") from exc

        self._request_topic = request_topic
        self._response_topic = response_topic
        self._handler = handler
        self._client = mqtt.Client(client_id=client_id or f"pi-voice-bridge-{uuid4().hex[:8]}")
        if username or password:
            self._client.username_pw_set(username=username, password=password)
        self._client.on_message = self._on_message
        self._client.connect(host, port, keepalive_seconds)
        self._client.subscribe(self._request_topic)
        self._client.loop_start()

    def close(self) -> None:
        self._client.loop_stop()
        self._client.disconnect()

    def _on_message(self, client, userdata, msg) -> None:  # pragma: no cover - callback glue.
        del client, userdata
        payload: dict[str, Any] | None = None
        try:
            payload = json.loads(msg.payload.decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("MQTT request must be a JSON object")
            response = self._handler(payload)
        except Exception as exc:
            response = {
                "id": None,
                "ok": False,
                "error_code": ConnectorErrorCode.REMOTE_FAILURE.value,
                "message": str(exc),
                "retryable": False,
            }
        reply_topic = payload.get("reply_topic") if isinstance(payload, dict) else None
        if not isinstance(reply_topic, str) or not reply_topic.strip():
            reply_topic = self._response_topic
        self._client.publish(reply_topic, json.dumps(response, ensure_ascii=False))


class MqttConnector(ChatConnector):
    def __init__(
        self,
        transport: MqttRpcTransport,
        *,
        request_topic: str,
        connector_name: str = "mqtt",
    ) -> None:
        self._transport = transport
        self._request_topic = request_topic
        self.connector_name = connector_name
        self.supports_streaming = False

    def send_chat(
        self,
        *,
        session_key: str,
        message: str,
        timeout_ms: int,
        idle_after_content_ms: int,
        context_messages: list[dict[str, str]] | None = None,
        allow_tools: bool = True,
    ) -> OpenClawChatResult:
        del context_messages, allow_tools
        request_id = uuid4().hex
        try:
            response = self._transport.request(
                topic=self._request_topic,
                payload={
                    "type": "assistant.chat",
                    "id": request_id,
                    "session_key": session_key,
                    "message": message,
                    "timeout_ms": timeout_ms,
                    "idle_after_content_ms": idle_after_content_ms,
                },
                timeout_ms=timeout_ms,
            )
            return self._result_from_response(
                session_key=session_key,
                request_id=request_id,
                response=response,
            )
        except Exception as exc:
            raise self._translate_error(exc) from exc

    def stream_chat(
        self,
        *,
        session_key: str,
        message: str,
        timeout_ms: int,
        idle_after_content_ms: int,
        context_messages: list[dict[str, str]] | None = None,
        allow_tools: bool = True,
    ) -> Iterator[OpenClawStreamEvent]:
        result = self.send_chat(
            session_key=session_key,
            message=message,
            timeout_ms=timeout_ms,
            idle_after_content_ms=idle_after_content_ms,
            context_messages=context_messages,
            allow_tools=allow_tools,
        )
        yield build_final_stream_event(result)

    def _result_from_response(
        self,
        *,
        session_key: str,
        request_id: str,
        response: dict[str, Any],
    ) -> OpenClawChatResult:
        if not isinstance(response, dict):
            raise ProtocolConnectorError(
                connector_name=self.connector_name,
                error_code=ConnectorErrorCode.BAD_RESPONSE.value,
                message="MQTT connector returned an invalid response",
                retryable=False,
            )

        error = response.get("error")
        if isinstance(error, dict):
            raise ProtocolConnectorError(
                connector_name=self.connector_name,
                error_code=str(error.get("code", ConnectorErrorCode.REMOTE_FAILURE.value)),
                message=str(error.get("message", "MQTT RPC failed")),
                retryable=bool(error.get("retryable", False)),
                details={"error": error, "topic": self._request_topic},
            )

        if response.get("ok") is False:
            raise ProtocolConnectorError(
                connector_name=self.connector_name,
                error_code=str(response.get("error_code", ConnectorErrorCode.REMOTE_FAILURE.value)),
                message=str(response.get("message", "MQTT RPC failed")),
                retryable=bool(response.get("retryable", False)),
                details={"topic": self._request_topic},
            )

        result = response.get("result")
        payload = result if isinstance(result, dict) else response
        normalized_payload = dict(payload)
        normalized_payload.setdefault("id", response.get("id") or request_id)
        return result_from_payload(
            session_key=session_key,
            payload=normalized_payload,
            default_run_id=request_id,
        )

    def _translate_error(self, exc: Exception) -> ProtocolConnectorError:
        return normalize_transport_error(self.connector_name, exc)
