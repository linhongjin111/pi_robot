from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class RuntimeNodeSpec:
    node_name: str
    executable: str
    module: str
    class_name: str


_DEFAULT_RUNTIME_NODE_SPECS = (
    RuntimeNodeSpec(
        node_name="wake_word_node",
        executable="wake_word_node",
        module="pi_voice_terminal.nodes.wake_word_node",
        class_name="WakeWordNode",
    ),
    RuntimeNodeSpec(
        node_name="session_orchestrator_node",
        executable="session_orchestrator_node",
        module="pi_voice_terminal.nodes.session_orchestrator_node",
        class_name="SessionOrchestratorNode",
    ),
    RuntimeNodeSpec(
        node_name="audio_frontend_node",
        executable="audio_frontend_node",
        module="pi_voice_terminal.nodes.audio_frontend_node",
        class_name="AudioFrontendNode",
    ),
    RuntimeNodeSpec(
        node_name="llm_router_node",
        executable="llm_router_node",
        module="pi_voice_terminal.nodes.llm_router_node",
        class_name="LlmRouterNode",
    ),
    RuntimeNodeSpec(
        node_name="tool_hub_node",
        executable="tool_hub_node",
        module="pi_voice_terminal.nodes.tool_hub_node",
        class_name="ToolHubNode",
    ),
    RuntimeNodeSpec(
        node_name="expression_display_node",
        executable="expression_display_node",
        module="pi_voice_terminal.nodes.expression_display_node",
        class_name="ExpressionDisplayNode",
    ),
    RuntimeNodeSpec(
        node_name="vision_tracking_node",
        executable="vision_tracking_node",
        module="pi_voice_terminal.nodes.vision_tracking_node",
        class_name="VisionTrackingNode",
    ),
    RuntimeNodeSpec(
        node_name="focus_guardian_node",
        executable="focus_guardian_node",
        module="pi_voice_terminal.nodes.focus_guardian_node",
        class_name="FocusGuardianNode",
    ),
    RuntimeNodeSpec(
        node_name="flowmate_sync_node",
        executable="flowmate_sync_node",
        module="pi_voice_terminal.nodes.flowmate_sync_node",
        class_name="FlowMateSyncNode",
    ),
    RuntimeNodeSpec(
        node_name="mqtt_bridge_node",
        executable="mqtt_bridge_node",
        module="pi_voice_terminal.nodes.mqtt_bridge_node",
        class_name="MqttBridgeNode",
    ),
    RuntimeNodeSpec(
        node_name="serial_rpc_bridge_node",
        executable="serial_rpc_bridge_node",
        module="pi_voice_terminal.nodes.serial_rpc_bridge_node",
        class_name="SerialRpcBridgeNode",
    ),
    RuntimeNodeSpec(
        node_name="tts_bridge_node",
        executable="tts_bridge_node",
        module="pi_voice_terminal.nodes.tts_bridge_node",
        class_name="TtsBridgeNode",
    ),
    RuntimeNodeSpec(
        node_name="metrics_node",
        executable="metrics_node",
        module="pi_voice_terminal.nodes.metrics_node",
        class_name="MetricsNode",
    ),
)


def _env_enabled(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    normalized = raw.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    return default


def default_runtime_node_specs(*, include_metrics: bool = True) -> tuple[RuntimeNodeSpec, ...]:
    specs = _DEFAULT_RUNTIME_NODE_SPECS
    if not _env_enabled("FLOWMATE_SYNC_ENABLED", False):
        specs = tuple(spec for spec in specs if spec.executable != "flowmate_sync_node")
    if not include_metrics:
        specs = tuple(spec for spec in specs if spec.executable != "metrics_node")
    return specs
