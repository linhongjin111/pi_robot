from __future__ import annotations

from ..core.capability_registry import default_capability_registry
from ..core.clients import OpenClawGatewayClient
from ..core.config import EndpointConfig
from .base import ChatConnector
from .openai_http import OpenAIHttpConnector
from .openclaw_ws import OpenClawWsConnector


def build_chat_connectors(config: EndpointConfig) -> tuple[ChatConnector, ...]:
    connectors: list[ChatConnector] = []
    function_tools = default_capability_registry().list_function_tools()

    openai_http_url = config.openai_http_base_url.strip()
    if openai_http_url.startswith(("http://", "https://")):
        connectors.append(
            OpenAIHttpConnector(
                OpenClawGatewayClient(
                    openai_http_url,
                    token=config.openclaw_token,
                    state_dir=config.openclaw_client_state_dir,
                    idle_after_content_ms=config.openclaw_idle_after_content_ms,
                    client_version=config.assistant_device_version,
                    function_tools=function_tools,
                ),
                connector_name="openai_http",
            )
        )

    openclaw_ws_url = config.openclaw_ws_base_url.strip()
    if openclaw_ws_url.startswith(("ws://", "wss://")):
        connectors.append(
            OpenClawWsConnector(
                OpenClawGatewayClient(
                    openclaw_ws_url,
                    token=config.openclaw_token,
                    state_dir=config.openclaw_client_state_dir,
                    idle_after_content_ms=config.openclaw_idle_after_content_ms,
                    client_version=config.assistant_device_version,
                ),
                connector_name="openclaw_ws",
            )
        )

    if connectors:
        return tuple(connectors)

    fallback_url = config.grok2api_base_url.strip()
    if fallback_url.startswith(("ws://", "wss://")):
        return (
            OpenClawWsConnector(
                OpenClawGatewayClient(
                    fallback_url,
                    token=config.openclaw_token,
                    state_dir=config.openclaw_client_state_dir,
                    idle_after_content_ms=config.openclaw_idle_after_content_ms,
                    client_version=config.assistant_device_version,
                ),
                connector_name="openclaw_ws",
            ),
        )
    if fallback_url.startswith(("http://", "https://")):
        return (
            OpenAIHttpConnector(
                OpenClawGatewayClient(
                    fallback_url,
                    token=config.openclaw_token,
                    state_dir=config.openclaw_client_state_dir,
                    idle_after_content_ms=config.openclaw_idle_after_content_ms,
                    client_version=config.assistant_device_version,
                    function_tools=function_tools,
                ),
                connector_name="openai_http",
            ),
        )
    raise ValueError("No valid remote connector endpoints configured")
