from __future__ import annotations

from threading import Thread
from time import monotonic

from std_msgs.msg import String

from ._ros import Node, rclpy, require_rclpy
from ..core.clients import OpenClawChatRequest, sanitize_spoken_reply_text
from ..core.config import EndpointConfig
from ..core.envelopes import DialogChunkEnvelope, DialogReplyEnvelope, DialogRequestEnvelope, now_ms
from ..core.llm_router import DialogRouteSelection, LLMRouter
from ..core.streaming import ReplyTextChunker
from ..protocols.factory import build_chat_connectors
from ..core.topics import (
    ASSISTANT_DIALOG_CHUNK_TOPIC,
    ASSISTANT_DIALOG_REPLY_TOPIC,
    ASSISTANT_DIALOG_REQUEST_TOPIC,
)


class LlmRouterNode(Node):
    def __init__(self) -> None:
        super().__init__("llm_router_node")
        self._config = EndpointConfig.from_env()
        self._router = LLMRouter(
            build_chat_connectors(self._config, ros_node=self),
            local_intent=None,
            enable_fast_path=False,
            retry_attempts=self._config.llm_retry_attempts,
            circuit_breaker_threshold=self._config.llm_circuit_breaker_threshold,
            circuit_breaker_cooldown_s=float(self._config.llm_circuit_breaker_cooldown_seconds),
            provider_order=self._config.llm_provider_order,
        )
        self._dialog_chunk_publisher = self.create_publisher(String, ASSISTANT_DIALOG_CHUNK_TOPIC, 10)
        self._dialog_reply_publisher = self.create_publisher(String, ASSISTANT_DIALOG_REPLY_TOPIC, 10)
        self._subscription = self.create_subscription(
            String, ASSISTANT_DIALOG_REQUEST_TOPIC, self._handle_dialog_request, 10
        )

    def _handle_dialog_request(self, msg: String) -> None:
        request = DialogRequestEnvelope.from_json(msg.data)
        Thread(
            target=self._run_request,
            name=f"llm-router-{request.session_id[:8]}",
            kwargs={"request": request},
            daemon=True,
        ).start()

    def _run_request(self, *, request: DialogRequestEnvelope) -> None:
        selection = DialogRouteSelection(
            route_type=request.route_type,
            clean_text=request.text,
            gateway_request=OpenClawChatRequest(
                message=request.gateway_message or request.text,
                idle_after_content_ms=request.idle_after_content_ms,
                context_messages=request.context_messages,
                allow_tools=request.allow_tools,
            ),
        )
        if request.route_type == "llm_stream":
            self._run_streaming_request(request=request, selection=selection)
            return
        self._run_structured_request(request=request, selection=selection)

    def _run_structured_request(
        self,
        *,
        request: DialogRequestEnvelope,
        selection: DialogRouteSelection,
    ) -> None:
        started = monotonic()
        try:
            result = self._router.complete_dialog(
                session_id=request.conversation_id or request.session_id,
                selection=selection,
                timeout_ms=self._config.openclaw_chat_timeout_ms,
            )
            envelope = DialogReplyEnvelope(
                session_id=request.session_id,
                reply_text=result.reply.reply_text,
                created_at_ms=now_ms(),
                session_started_at_ms=request.session_started_at_ms,
                latency_ms=int((monotonic() - started) * 1000),
                actions=[
                    {"name": action.name, "arguments": action.arguments}
                    for action in result.reply.actions
                ],
                run_id=result.run_id,
                provider=result.provider_name,
                fallback_reason=result.fallback_reason,
                error_code=result.error_code,
                conversation_id=request.conversation_id,
                turn_index=request.turn_index,
            )
        except Exception as exc:
            envelope = DialogReplyEnvelope(
                session_id=request.session_id,
                reply_text="网络暂时不可用，请稍后再试。",
                created_at_ms=now_ms(),
                session_started_at_ms=request.session_started_at_ms,
                latency_ms=int((monotonic() - started) * 1000),
                error=str(exc),
                conversation_id=request.conversation_id,
                turn_index=request.turn_index,
            )
        self._dialog_reply_publisher.publish(String(data=envelope.to_json()))

    def _run_streaming_request(
        self,
        *,
        request: DialogRequestEnvelope,
        selection: DialogRouteSelection,
    ) -> None:
        started = monotonic()
        chunker = ReplyTextChunker() if self._config.streaming_tts_enabled else None
        chunk_index = 0
        final_envelope: DialogReplyEnvelope | None = None
        try:
            for event in self._router.stream_dialog(
                session_id=request.conversation_id or request.session_id,
                selection=selection,
                timeout_ms=self._config.openclaw_chat_timeout_ms,
            ):
                if event.kind == "assistant_text" and chunker is not None:
                    for chunk in chunker.push(event.delta):
                        chunk_index += 1
                        self._dialog_chunk_publisher.publish(
                            String(
                                data=DialogChunkEnvelope(
                                    session_id=request.session_id,
                                    text=chunk,
                                    created_at_ms=now_ms(),
                                    session_started_at_ms=request.session_started_at_ms,
                                    chunk_index=chunk_index,
                                    is_final_chunk=False,
                                    run_id=event.run_id,
                                    conversation_id=request.conversation_id,
                                    turn_index=request.turn_index,
                                ).to_json()
                            )
                        )
                elif event.kind == "final" and event.result is not None:
                    trailing_chunk = chunker.flush() if chunker is not None else ""
                    if trailing_chunk:
                        chunk_index += 1
                        self._dialog_chunk_publisher.publish(
                            String(
                                data=DialogChunkEnvelope(
                                    session_id=request.session_id,
                                    text=trailing_chunk,
                                    created_at_ms=now_ms(),
                                    session_started_at_ms=request.session_started_at_ms,
                                    chunk_index=chunk_index,
                                    is_final_chunk=False,
                                    run_id=event.run_id,
                                    conversation_id=request.conversation_id,
                                    turn_index=request.turn_index,
                                ).to_json()
                            )
                        )
                    final_envelope = DialogReplyEnvelope(
                        session_id=request.session_id,
                        reply_text=sanitize_spoken_reply_text(event.result.reply_text),
                        created_at_ms=now_ms(),
                        session_started_at_ms=request.session_started_at_ms,
                        latency_ms=int((monotonic() - started) * 1000),
                        actions=[
                            {"name": action.name, "arguments": action.arguments}
                            for action in event.result.actions
                        ],
                        run_id=event.result.run_id,
                        provider=(
                            event.payload.get("provider")
                            if isinstance(event.payload.get("provider"), str)
                            else None
                        ),
                        fallback_reason=(
                            event.payload.get("fallback_reason")
                            if isinstance(event.payload.get("fallback_reason"), str)
                            else None
                        ),
                        conversation_id=request.conversation_id,
                        turn_index=request.turn_index,
                    )
            if final_envelope is None:
                raise RuntimeError("OpenClaw stream ended without final result")
        except Exception as exc:
            final_envelope = DialogReplyEnvelope(
                session_id=request.session_id,
                reply_text="网络暂时不可用，请稍后再试。",
                created_at_ms=now_ms(),
                session_started_at_ms=request.session_started_at_ms,
                latency_ms=int((monotonic() - started) * 1000),
                error=str(exc),
                conversation_id=request.conversation_id,
                turn_index=request.turn_index,
            )
        self._dialog_reply_publisher.publish(String(data=final_envelope.to_json()))


def main(args: list[str] | None = None) -> None:
    require_rclpy()
    rclpy.init(args=args)
    node = LlmRouterNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()
