from __future__ import annotations

import json
from threading import Lock
from threading import Event, Thread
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


class SerialRpcTransport(Protocol):
    def call(self, *, method: str, params: dict[str, Any], timeout_ms: int) -> dict[str, Any]: ...


class CallbackSerialRpcTransport:
    def __init__(self, handler: Callable[[str, dict[str, Any], int], dict[str, Any]]) -> None:
        self._handler = handler

    def call(self, *, method: str, params: dict[str, Any], timeout_ms: int) -> dict[str, Any]:
        return self._handler(method, params, timeout_ms)


class SerialJsonRpcTransport:
    def __init__(
        self,
        *,
        port: str,
        baudrate: int,
        read_timeout_ms: int = 1000,
    ) -> None:
        try:
            import serial  # type: ignore[import-not-found]
        except ImportError as exc:  # pragma: no cover - depends on optional runtime package.
            raise RuntimeError("pyserial is required for serial RPC runtime transport") from exc

        self._lock = Lock()
        self._pending: dict[str, dict[str, Any]] = {}
        self._closed = Event()
        self._serial = serial.Serial(
            port=port,
            baudrate=baudrate,
            timeout=max(0.05, read_timeout_ms / 1000),
            write_timeout=max(0.05, read_timeout_ms / 1000),
        )
        self._reader = Thread(target=self._read_loop, name="serial-rpc-client", daemon=True)
        self._reader.start()

    def call(self, *, method: str, params: dict[str, Any], timeout_ms: int) -> dict[str, Any]:
        request_id = params.get("id")
        if not isinstance(request_id, str) or not request_id.strip():
            raise ValueError("Serial RPC params require string id")
        event = Event()
        with self._lock:
            self._pending[request_id] = {"event": event, "response": None}
        self._serial.write(
            (json.dumps({"id": request_id, "method": method, "params": params}, ensure_ascii=False) + "\n").encode(
                "utf-8"
            )
        )
        if not event.wait(max(0.001, timeout_ms / 1000)):
            with self._lock:
                self._pending.pop(request_id, None)
            raise TimeoutError(f"Timed out waiting for serial RPC response {request_id}")
        with self._lock:
            entry = self._pending.pop(request_id, None)
        if entry is None or not isinstance(entry.get("response"), dict):
            raise RuntimeError(f"Serial RPC response {request_id} was lost")
        return entry["response"]

    def close(self) -> None:
        self._closed.set()
        self._reader.join(timeout=1.0)
        self._serial.close()

    def _read_loop(self) -> None:  # pragma: no cover - exercised through runtime bridge wiring.
        while not self._closed.is_set():
            try:
                raw_line = self._serial.readline()
            except Exception:
                if self._closed.is_set():
                    return
                continue
            if not raw_line:
                continue
            try:
                payload = json.loads(raw_line.decode("utf-8").strip())
            except Exception:
                continue
            if not isinstance(payload, dict):
                continue
            response_id = payload.get("id")
            if not isinstance(response_id, str):
                continue
            with self._lock:
                entry = self._pending.get(response_id)
                if entry is None:
                    continue
                entry["response"] = payload
                event = entry.get("event")
            if isinstance(event, Event):
                event.set()


class SerialRpcBridgeServer:
    def __init__(
        self,
        *,
        port: str,
        baudrate: int,
        read_timeout_ms: int,
        handler: Callable[[dict[str, Any]], dict[str, Any]],
    ) -> None:
        try:
            import serial  # type: ignore[import-not-found]
        except ImportError as exc:  # pragma: no cover - depends on optional runtime package.
            raise RuntimeError("pyserial is required for serial RPC runtime bridge") from exc

        self._handler = handler
        self._closed = Event()
        self._serial = serial.Serial(
            port=port,
            baudrate=baudrate,
            timeout=max(0.05, read_timeout_ms / 1000),
            write_timeout=max(0.05, read_timeout_ms / 1000),
        )
        self._reader = Thread(target=self._read_loop, name="serial-rpc-bridge", daemon=True)
        self._reader.start()

    def close(self) -> None:
        self._closed.set()
        self._reader.join(timeout=1.0)
        self._serial.close()

    def _read_loop(self) -> None:  # pragma: no cover - exercised through runtime bridge wiring.
        while not self._closed.is_set():
            try:
                raw_line = self._serial.readline()
            except Exception:
                if self._closed.is_set():
                    return
                continue
            if not raw_line:
                continue
            try:
                request = json.loads(raw_line.decode("utf-8").strip())
                if not isinstance(request, dict):
                    raise ValueError("Serial RPC request must be a JSON object")
                response = self._handler(request)
            except Exception as exc:
                response = {
                    "id": None,
                    "ok": False,
                    "error_code": ConnectorErrorCode.REMOTE_FAILURE.value,
                    "message": str(exc),
                    "retryable": False,
                }
            self._serial.write((json.dumps(response, ensure_ascii=False) + "\n").encode("utf-8"))


class SerialRpcConnector(ChatConnector):
    def __init__(
        self,
        transport: SerialRpcTransport,
        *,
        connector_name: str = "serial_rpc",
        handshake_method: str = "session.hello",
        chat_method: str = "chat.send",
    ) -> None:
        self._transport = transport
        self.connector_name = connector_name
        self.supports_streaming = False
        self._handshake_method = handshake_method
        self._chat_method = chat_method
        self._handshake_complete = False
        self._handshake_lock = Lock()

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
            self._ensure_handshake(timeout_ms=timeout_ms)
            response = self._transport.call(
                method=self._chat_method,
                params={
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

    def _ensure_handshake(self, *, timeout_ms: int) -> None:
        if self._handshake_complete:
            return
        with self._handshake_lock:
            if self._handshake_complete:
                return
            response = self._transport.call(
                method=self._handshake_method,
                params={"protocol": "assistant.serial.rpc.v1"},
                timeout_ms=min(timeout_ms, 2000),
            )
            if not isinstance(response, dict):
                raise ProtocolConnectorError(
                    connector_name=self.connector_name,
                    error_code=ConnectorErrorCode.BAD_RESPONSE.value,
                    message="Serial RPC handshake returned an invalid response",
                    retryable=False,
                )
            if response.get("ok") is False:
                raise ProtocolConnectorError(
                    connector_name=self.connector_name,
                    error_code=str(response.get("error_code", ConnectorErrorCode.AUTH.value)),
                    message=str(response.get("message", "Serial RPC handshake failed")),
                    retryable=bool(response.get("retryable", False)),
                    details={"response": response},
                )
            self._handshake_complete = True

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
                message="Serial RPC returned an invalid response",
                retryable=False,
            )
        if response.get("ok") is False:
            raise ProtocolConnectorError(
                connector_name=self.connector_name,
                error_code=str(response.get("error_code", ConnectorErrorCode.REMOTE_FAILURE.value)),
                message=str(response.get("message", "Serial RPC request failed")),
                retryable=bool(response.get("retryable", False)),
                details={"response": response},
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
