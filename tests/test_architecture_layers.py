from pi_voice_terminal.boards.rpi4_voice_hat import Rpi4VoiceHatBoardProfile
from pi_voice_terminal.core.capability_registry import default_capability_registry
from pi_voice_terminal.core.contracts import SkillAction
from pi_voice_terminal.core.llm_router import LLMRouter
from pi_voice_terminal.core.local_intent import LocalIntentFastPath
from pi_voice_terminal.core.session_orchestrator import SessionOrchestrator
from pi_voice_terminal.core.tool_hub import ToolHub


def test_default_capability_registry_remains_single_source_for_tools() -> None:
    registry = default_capability_registry()

    assert [capability.name for capability in registry.list_capabilities()] == [
        "query_status",
        "set_volume",
        "set_led",
        "servo_wave",
    ]
    assert [capability.mcp_name for capability in registry.list_mcp_capabilities()] == [
        "self.get_device_status",
        "self.audio_speaker.set_volume",
        "self.light.set_color",
        "self.servo.wave",
    ]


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
