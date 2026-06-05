import json
from pathlib import Path
from time import sleep

import pytest

from pi_voice_terminal.boards.base import BoardProfile, CapabilityBinding
from pi_voice_terminal.boards.rpi4_voice_hat import Rpi4VoiceHatBoardProfile
from pi_voice_terminal.core.capability_registry import (
    CapabilityDefinition,
    CapabilityRegistry,
    default_capability_registry,
)
from pi_voice_terminal.core.clients import OpenClawChatResult
from pi_voice_terminal.core.contracts import SkillAction
from pi_voice_terminal.core.llm_router import LLMRouter
from pi_voice_terminal.core.local_intent import LocalIntentFastPath
from pi_voice_terminal.core.session_orchestrator import SessionOrchestrator
from pi_voice_terminal.core.tool_hub import ToolExecutionTimeoutError, ToolHub, ToolPermissionError
from pi_voice_terminal.protocols.base import ConnectorErrorCode, ProtocolConnectorError


def test_default_capability_registry_remains_single_source_for_tools() -> None:
    registry = default_capability_registry()

    assert [capability.name for capability in registry.list_capabilities()] == [
        "query_status",
        "set_volume",
        "set_led",
        "set_face_expression",
        "servo_wave",
        "servo_shake",
        "servo_nod",
        "start_tracking",
        "stop_tracking",
        "start_focus_session",
        "pause_focus_session",
        "resume_focus_session",
        "stop_focus_session",
        "query_focus_status",
    ]
    assert [capability.mcp_name for capability in registry.list_mcp_capabilities()] == [
        "self.get_device_status",
        "self.audio_speaker.set_volume",
        "self.light.set_color",
        "self.face.set_expression",
        "self.servo.wave",
        "self.servo.shake",
        "self.servo.nod",
        "self.tracking.start",
        "self.tracking.stop",
        "self.focus.start",
        "self.focus.pause",
        "self.focus.resume",
        "self.focus.stop",
        "self.focus.status",
    ]
    assert [tool["function"]["name"] for tool in registry.list_function_tools()] == [
        "query_status",
        "set_volume",
        "set_led",
        "set_face_expression",
        "servo_wave",
        "servo_shake",
        "servo_nod",
        "start_tracking",
        "stop_tracking",
        "start_focus_session",
        "pause_focus_session",
        "resume_focus_session",
        "stop_focus_session",
        "query_focus_status",
    ]
    tool_descriptions = "\n".join(
        str(tool["function"].get("description", "")) for tool in registry.list_function_tools()
    )
    assert "yes-style" not in tool_descriptions
    assert "no-style" not in tool_descriptions

    capability, normalized_arguments = registry.normalize_mcp_arguments(
        "self.audio_speaker.set_volume",
        {"volume": 25},
    )
    assert capability.name == "set_volume"
    assert normalized_arguments == {"level": 25}


def test_tool_hub_dispatches_skill_action_via_board_profile_mapping() -> None:
    class FakeSystemAdapter:
        def query_status_text(self) -> str:
            return '{"ok":true}'

        def set_volume(self, level: int) -> str:
            return f"volume set to {level}%"

        def close(self) -> None:
            return None

    class FakeLedAdapter:
        def __init__(self) -> None:
            self.events: list[str] = []

        def set_color(self, color: str) -> None:
            self.events.append(color)

        def off(self) -> None:
            self.events.append("off")

        def close(self) -> None:
            self.events.append("close")

    class FakeServoAdapter:
        def wave(self, count: int = 1) -> str:
            return f"servo x{count}"

        def close(self) -> None:
            return None

    led = FakeLedAdapter()
    hub = ToolHub(
        registry=default_capability_registry(),
        board_profile=Rpi4VoiceHatBoardProfile(
            led_red_gpio_pin=17,
            led_green_gpio_pin=27,
            led_blue_gpio_pin=22,
            led_default_color="red",
        ),
        adapters={
            "system": FakeSystemAdapter(),
            "gpio": led,
            "servo": FakeServoAdapter(),
        },
    )

    receipt = hub.execute_skill_action(
        SkillAction(name="set_led", arguments={"on": True, "color": "green"})
    )

    assert receipt.ok is True
    assert receipt.message == "rgb led green on via GPIO17/GPIO27/GPIO22"
    assert led.events == ["green"]


def test_tool_hub_enforces_permission_scope_allowlist() -> None:
    class FakeLedAdapter:
        def set_color(self, color: str) -> None:
            del color

        def off(self) -> None:
            return None

        def close(self) -> None:
            return None

    hub = ToolHub(
        registry=default_capability_registry(),
        board_profile=Rpi4VoiceHatBoardProfile(),
        adapters={"gpio": FakeLedAdapter(), "system": object(), "servo": object()},
        allowed_permission_scopes={"device.status.read"},
    )

    with pytest.raises(ToolPermissionError, match="Permission denied"):
        hub.execute_skill_action(SkillAction(name="set_led", arguments={"on": True}))

    hub.close()


def test_tool_hub_rejects_capability_when_board_constraint_mismatches() -> None:
    class FakeLedAdapter:
        def set_color(self, color: str) -> None:
            del color

        def off(self) -> None:
            return None

    board = BoardProfile(
        name="test_board",
        capability_bindings=[
            CapabilityBinding(capability_name="set_led", adapter_name="gpio", config={})
        ],
    )
    hub = ToolHub(
        registry=default_capability_registry(),
        board_profile=board,
        adapters={"gpio": FakeLedAdapter()},
    )

    with pytest.raises(ValueError, match="not allowed on board"):
        hub.execute_skill_action(SkillAction(name="set_led", arguments={"on": True}))

    hub.close()


def test_tool_hub_enforces_timeout_and_writes_audit_log(tmp_path: Path) -> None:
    class SlowSystemAdapter:
        def query_status_text(self) -> str:
            sleep(0.05)
            return '{"ok":true}'

        def close(self) -> None:
            return None

    registry = CapabilityRegistry(
        [
            CapabilityDefinition(
                name="query_status",
                description="Query test status",
                input_schema={
                    "type": "object",
                    "properties": {},
                    "required": [],
                    "additionalProperties": False,
                },
                execution_mode="local_sync",
                timeout_ms=5,
                idempotent=True,
                permission_scope="device.status.read",
                adapter="system",
                board_constraints=("test_board",),
                legacy_action_name="query_status",
                mcp_name="self.get_device_status",
            )
        ]
    )
    board = BoardProfile(
        name="test_board",
        capability_bindings=[
            CapabilityBinding(capability_name="query_status", adapter_name="system", config={})
        ],
    )
    audit_log_path = tmp_path / "tool_hub_audit.jsonl"
    hub = ToolHub(
        registry=registry,
        board_profile=board,
        adapters={"system": SlowSystemAdapter()},
        allowed_permission_scopes={"device.status.read"},
        audit_log_path=str(audit_log_path),
    )

    with pytest.raises(ToolExecutionTimeoutError, match="timed out"):
        hub.execute_skill_action(SkillAction(name="query_status", arguments={}), actor="test")

    records = [
        json.loads(line)
        for line in audit_log_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(records) == 1
    assert records[0]["capability_name"] == "query_status"
    assert records[0]["ok"] is False
    assert records[0]["actor"] == "test"

    hub.close()


def test_llm_router_falls_back_to_local_fast_path_when_remote_call_fails() -> None:
    class FailingConnector:
        def send_chat(self, **kwargs):
            raise RuntimeError("gateway offline")

    router = LLMRouter(
        FailingConnector(),
        local_intent=LocalIntentFastPath(),
        enable_fast_path=False,
    )

    selection = router.select_route("打开绿灯", session_id="s1")
    result = router.complete_dialog(
        session_id="s1",
        selection=selection,
        timeout_ms=1000,
    )

    assert result.route_type == "local_fallback"
    assert result.reply.reply_text == "好的，已打开绿灯。"
    assert [action.name for action in result.reply.actions] == ["set_led"]
    assert result.reply.actions[0].arguments == {"on": True, "color": "green"}


def test_llm_router_retries_retryable_provider_error_before_succeeding() -> None:
    class FlakyConnector:
        connector_name = "primary"
        supports_streaming = True

        def __init__(self) -> None:
            self.calls = 0

        def send_chat(self, **kwargs):
            del kwargs
            self.calls += 1
            if self.calls == 1:
                raise ProtocolConnectorError(
                    connector_name=self.connector_name,
                    error_code=ConnectorErrorCode.UNAVAILABLE.value,
                    message="gateway warming up",
                    retryable=True,
                )
            return OpenClawChatResult(
                run_id="run-1",
                session_key="assistant:s1",
                reply_text="你好",
                actions=[],
            )

        def stream_chat(self, **kwargs):
            del kwargs
            return iter(())

    connector = FlakyConnector()
    router = LLMRouter(connector, retry_attempts=2)

    selection = router.select_route("你是谁", session_id="s1")
    result = router.complete_dialog(session_id="s1", selection=selection, timeout_ms=1000)

    assert connector.calls == 2
    assert result.provider_name == "primary"
    assert result.attempt_count == 2
    assert result.reply.reply_text == "你好"


def test_llm_router_uses_backup_provider_when_primary_circuit_is_open() -> None:
    class FailingConnector:
        connector_name = "primary"
        supports_streaming = True

        def __init__(self) -> None:
            self.calls = 0

        def send_chat(self, **kwargs):
            del kwargs
            self.calls += 1
            raise ProtocolConnectorError(
                connector_name=self.connector_name,
                error_code=ConnectorErrorCode.UNAVAILABLE.value,
                message="gateway offline",
                retryable=True,
            )

        def stream_chat(self, **kwargs):
            del kwargs
            return iter(())

    class BackupConnector:
        connector_name = "backup"
        supports_streaming = True

        def __init__(self) -> None:
            self.calls = 0

        def send_chat(self, **kwargs):
            del kwargs
            self.calls += 1
            return OpenClawChatResult(
                run_id=f"run-{self.calls}",
                session_key="assistant:s1",
                reply_text="备用 provider 回复",
                actions=[],
            )

        def stream_chat(self, **kwargs):
            del kwargs
            return iter(())

    primary = FailingConnector()
    backup = BackupConnector()
    router = LLMRouter(
        [primary, backup],
        retry_attempts=1,
        circuit_breaker_threshold=1,
        circuit_breaker_cooldown_s=60,
        provider_order=("primary", "backup"),
    )

    selection = router.select_route("你是谁", session_id="s1")
    first = router.complete_dialog(session_id="s1", selection=selection, timeout_ms=1000)
    second = router.complete_dialog(session_id="s1", selection=selection, timeout_ms=1000)

    assert first.provider_name == "backup"
    assert second.provider_name == "backup"
    assert primary.calls == 1
    assert backup.calls == 2


def test_llm_router_reports_fallback_reason_when_it_drops_to_local_intent() -> None:
    class DeadConnector:
        connector_name = "primary"
        supports_streaming = True

        def send_chat(self, **kwargs):
            del kwargs
            raise ProtocolConnectorError(
                connector_name=self.connector_name,
                error_code=ConnectorErrorCode.UNAVAILABLE.value,
                message="gateway offline",
                retryable=False,
            )

        def stream_chat(self, **kwargs):
            del kwargs
            return iter(())

    router = LLMRouter(
        DeadConnector(),
        local_intent=LocalIntentFastPath(),
        enable_fast_path=False,
        retry_attempts=1,
    )

    selection = router.select_route("打开绿灯", session_id="s1")
    result = router.complete_dialog(session_id="s1", selection=selection, timeout_ms=1000)

    assert result.route_type == "local_fallback"
    assert result.provider_name == "local_fast_path"
    assert result.fallback_reason == ConnectorErrorCode.UNAVAILABLE.value
    assert result.error_code == ConnectorErrorCode.UNAVAILABLE.value
    assert [action.name for action in result.reply.actions] == ["set_led"]


def test_llm_router_does_not_turn_tool_only_response_into_hao_de() -> None:
    class ToolOnlyConnector:
        connector_name = "primary"
        supports_streaming = True

        def send_chat(self, **kwargs):
            del kwargs
            return OpenClawChatResult(
                run_id="run-tool-only",
                session_key="assistant:s1",
                reply_text="",
                actions=[SkillAction(name="servo_nod", arguments={"count": 1})],
            )

        def stream_chat(self, **kwargs):
            del kwargs
            return iter(())

    router = LLMRouter(ToolOnlyConnector(), retry_attempts=1)

    selection = router.select_route("你喜欢吃苹果吗", session_id="s1")
    result = router.complete_dialog(session_id="s1", selection=selection, timeout_ms=1000)

    assert result.reply.reply_text == ""
    assert result.reply.actions == [SkillAction(name="servo_nod", arguments={"count": 1})]


def test_session_orchestrator_returns_empty_reply_plan_for_blank_text() -> None:
    class UnusedConnector:
        def send_chat(self, **kwargs):
            raise AssertionError("connector should not be called")

    orchestrator = SessionOrchestrator(
        llm_router=LLMRouter(
            UnusedConnector(),
            local_intent=LocalIntentFastPath(),
            enable_fast_path=True,
        )
    )

    plan = orchestrator.plan_dialog(
        session_id="s1",
        session_started_at_ms=1,
        input_text="   ",
        asr_error=None,
    )

    assert plan.route_type == "empty"
    assert plan.envelope is not None
    assert plan.envelope.reply_text == "没听清，请再说一遍。"
