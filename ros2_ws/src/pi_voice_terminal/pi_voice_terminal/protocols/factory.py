from __future__ import annotations

from typing import Any

from ..core.capability_registry import default_capability_registry
from ..core.clients import OpenClawGatewayClient
from ..core.config import EndpointConfig
from .base import ChatConnector
from .mcp_connector import McpConnector
from .mqtt_connector import MqttConnector, PahoMqttTransport
from .openai_http import OpenAIHttpConnector
from .openclaw_ws import OpenClawWsConnector
from .ros_mcp_transport import RosMcpTransport
from .serial_rpc_connector import SerialJsonRpcTransport, SerialRpcConnector


def build_remote_provider_connectors(config: EndpointConfig) -> tuple[ChatConnector, ...]:
    function_tools = default_capability_registry().list_function_tools()
    connectors: list[ChatConnector] = []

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


def build_chat_connectors(
    config: EndpointConfig,
    *,
    ros_node: Any | None = None,
) -> tuple[ChatConnector, ...]:
    connectors = list(build_remote_provider_connectors(config))

    if config.llm_enable_mcp_connector and ros_node is not None:
        connectors.append(
            McpConnector(
                RosMcpTransport(ros_node),
                connector_name="mcp",
            )
        )

    if config.llm_enable_mqtt_connector and config.mqtt_broker_host:
        connectors.append(
            MqttConnector(
                PahoMqttTransport(
                    host=config.mqtt_broker_host,
                    port=config.mqtt_broker_port,
                    response_topic=config.mqtt_response_topic,
                    username=config.mqtt_username,
                    password=config.mqtt_password,
                    keepalive_seconds=config.mqtt_keepalive_seconds,
                ),
                request_topic=config.mqtt_request_topic,
                connector_name="mqtt",
            )
        )

    if config.llm_enable_serial_rpc_connector and config.serial_rpc_port:
        connectors.append(
            SerialRpcConnector(
                SerialJsonRpcTransport(
                    port=config.serial_rpc_port,
                    baudrate=config.serial_rpc_baudrate,
                    read_timeout_ms=config.serial_rpc_read_timeout_ms,
                ),
                connector_name="serial_rpc",
            )
        )

    return tuple(connectors)
