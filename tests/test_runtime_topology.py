from pi_voice_terminal.nodes.voice_terminal_node import build_runtime_nodes
from pi_voice_terminal.runtime_topology import default_runtime_node_specs


def test_default_runtime_node_specs_match_architecture_order(monkeypatch) -> None:
    monkeypatch.delenv("FLOWMATE_SYNC_ENABLED", raising=False)
    specs = default_runtime_node_specs()

    assert [spec.executable for spec in specs] == [
        "wake_word_node",
        "session_orchestrator_node",
        "audio_frontend_node",
        "llm_router_node",
        "tool_hub_node",
        "expression_display_node",
        "vision_tracking_node",
        "focus_guardian_node",
        "mqtt_bridge_node",
        "serial_rpc_bridge_node",
        "tts_bridge_node",
        "metrics_node",
    ]
    assert "focus_sensor_node" not in [spec.executable for spec in specs]
    assert "flowmate_sync_node" not in [spec.executable for spec in specs]
    assert all(spec.executable != "voice_terminal_node" for spec in specs)


def test_default_runtime_node_specs_can_include_flowmate_sync(monkeypatch) -> None:
    monkeypatch.setenv("FLOWMATE_SYNC_ENABLED", "true")

    specs = default_runtime_node_specs()

    assert [spec.executable for spec in specs] == [
        "wake_word_node",
        "session_orchestrator_node",
        "audio_frontend_node",
        "llm_router_node",
        "tool_hub_node",
        "expression_display_node",
        "vision_tracking_node",
        "focus_guardian_node",
        "flowmate_sync_node",
        "mqtt_bridge_node",
        "serial_rpc_bridge_node",
        "tts_bridge_node",
        "metrics_node",
    ]


def test_voice_terminal_host_builds_default_runtime_nodes_from_shared_topology(monkeypatch) -> None:
    monkeypatch.delenv("FLOWMATE_SYNC_ENABLED", raising=False)
    built = build_runtime_nodes(factory=lambda spec: spec.executable)

    assert built == [spec.executable for spec in default_runtime_node_specs()]
