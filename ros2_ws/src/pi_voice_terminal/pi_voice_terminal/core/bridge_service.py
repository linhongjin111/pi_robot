from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..protocols.base import ChatConnector
from .clients import OpenClawChatRequest
from .config import EndpointConfig
from .llm_router import DialogRouteSelection, LLMRouter


@dataclass(frozen=True)
class AssistantChatBridgeResult:
    reply_text: str
    actions: list[dict[str, Any]]
    run_id: str | None
    provider: str | None
    fallback_reason: str | None
    error_code: str | None

    def to_payload(self) -> dict[str, Any]:
        return {
            "reply_text": self.reply_text,
            "actions": self.actions,
            "run_id": self.run_id,
            "provider": self.provider,
            "fallback_reason": self.fallback_reason,
            "error_code": self.error_code,
        }


class AssistantChatBridgeService:
    def __init__(self, config: EndpointConfig, *, connectors: tuple[ChatConnector, ...]) -> None:
        self._router = LLMRouter(
            connectors,
            local_intent=None,
            enable_fast_path=False,
            retry_attempts=config.llm_retry_attempts,
            circuit_breaker_threshold=config.llm_circuit_breaker_threshold,
            circuit_breaker_cooldown_s=float(config.llm_circuit_breaker_cooldown_seconds),
            provider_order=config.llm_provider_order,
        )

    def complete_chat(
        self,
        *,
        session_key: str,
        message: str,
        timeout_ms: int,
        idle_after_content_ms: int,
    ) -> AssistantChatBridgeResult:
        selection = DialogRouteSelection(
            route_type="bridge_chat",
            clean_text=message,
            gateway_request=OpenClawChatRequest(
                message=message,
                idle_after_content_ms=idle_after_content_ms,
            ),
        )
        result = self._router.complete_dialog(
            session_id=session_key,
            selection=selection,
            timeout_ms=timeout_ms,
        )
        return AssistantChatBridgeResult(
            reply_text=result.reply.reply_text,
            actions=[
                {"name": action.name, "arguments": action.arguments}
                for action in result.reply.actions
            ],
            run_id=result.run_id,
            provider=result.provider_name,
            fallback_reason=result.fallback_reason,
            error_code=result.error_code,
        )
