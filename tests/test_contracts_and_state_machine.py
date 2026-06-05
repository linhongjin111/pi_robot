from pi_voice_terminal.core.contracts import DialogReply, SkillAction
from pi_voice_terminal.core.skills import DryRunActionExecutor
from pi_voice_terminal.core.state_machine import (
    AssistantState,
    SessionEvent,
    SessionEventType,
    SessionStateMachine,
)


def test_state_machine_happy_path_without_actions() -> None:
    machine = SessionStateMachine()

    start = machine.handle(SessionEvent(SessionEventType.START_LISTENING, session_id="s1"))
    assert start.state_to is AssistantState.LISTENING

    machine.handle(SessionEvent(SessionEventType.END_OF_SPEECH, session_id="s1"))
    machine.handle(SessionEvent(SessionEventType.START_ASR, session_id="s1"))
    machine.handle(SessionEvent(SessionEventType.ASR_COMPLETE, session_id="s1"))
    dialog = machine.handle(
        SessionEvent(
            SessionEventType.DIALOG_READY,
            session_id="s1",
            payload=DialogReply(reply_text="你好", session_id="s1"),
        )
    )

    assert dialog.state_to is AssistantState.SPEAKING
    assert dialog.payload["actions"] == 0


def test_state_machine_speaks_while_actions_execute() -> None:
    machine = SessionStateMachine()
    machine.handle(SessionEvent(SessionEventType.START_LISTENING, session_id="s1"))
    machine.handle(SessionEvent(SessionEventType.END_OF_SPEECH, session_id="s1"))
    machine.handle(SessionEvent(SessionEventType.START_ASR, session_id="s1"))
    machine.handle(SessionEvent(SessionEventType.ASR_COMPLETE, session_id="s1"))

    dialog = machine.handle(
        SessionEvent(
            SessionEventType.DIALOG_READY,
            session_id="s1",
            payload=DialogReply(
                reply_text="已打开灯",
                session_id="s1",
                actions=[SkillAction(name="set_led", arguments={"on": True})],
            ),
        )
    )

    assert dialog.state_to is AssistantState.SPEAKING
    finished = machine.handle(SessionEvent(SessionEventType.EXECUTION_COMPLETE, session_id="s1"))
    assert finished.state_to is AssistantState.SPEAKING


def test_thinking_timeout_falls_back_to_speaking() -> None:
    machine = SessionStateMachine()
    machine.handle(SessionEvent(SessionEventType.START_LISTENING, session_id="s1"))
    machine.handle(SessionEvent(SessionEventType.END_OF_SPEECH, session_id="s1"))
    machine.handle(SessionEvent(SessionEventType.START_ASR, session_id="s1"))
    machine.handle(SessionEvent(SessionEventType.ASR_COMPLETE, session_id="s1"))

    timeout = machine.handle(SessionEvent(SessionEventType.TIMEOUT, session_id="s1"))
    assert timeout.state_to is AssistantState.SPEAKING
    assert "fallback_reply" in timeout.payload


def test_state_machine_can_continue_from_speaking_to_followup_listening() -> None:
    machine = SessionStateMachine()
    machine.handle(SessionEvent(SessionEventType.START_LISTENING, session_id="s1"))
    machine.handle(SessionEvent(SessionEventType.END_OF_SPEECH, session_id="s1"))
    machine.handle(SessionEvent(SessionEventType.START_ASR, session_id="s1"))
    machine.handle(SessionEvent(SessionEventType.ASR_COMPLETE, session_id="s1"))
    machine.handle(
        SessionEvent(
            SessionEventType.DIALOG_READY,
            session_id="s1",
            payload=DialogReply(reply_text="你好", session_id="s1"),
        )
    )

    followup = machine.handle(
        SessionEvent(SessionEventType.START_FOLLOWUP_LISTENING, session_id="s2")
    )

    assert followup.state_to is AssistantState.LISTENING
    assert followup.session_id == "s2"


def test_supported_skill_validation_and_dry_run_execution() -> None:
    action = SkillAction(name="set_volume", arguments={"level": 35})
    action.validate()

    receipt = DryRunActionExecutor().execute(action)
    assert receipt.ok is True
    assert receipt.name == "set_volume"


def test_invalid_skill_arguments_raise() -> None:
    action = SkillAction(name="set_led", arguments={"on": "yes"})

    try:
        action.validate()
    except ValueError as exc:
        assert "boolean" in str(exc)
    else:
        raise AssertionError("Expected invalid action to raise ValueError")


def test_invalid_led_color_arguments_raise() -> None:
    action = SkillAction(name="set_led", arguments={"on": True, "color": "purple"})

    try:
        action.validate()
    except ValueError as exc:
        assert "red, green, blue" in str(exc)
    else:
        raise AssertionError("Expected invalid action to raise ValueError")


def test_skill_action_normalized_uses_registry_rules() -> None:
    action = SkillAction(name="set_led", arguments={"on": True, "color": "绿色"})

    normalized = action.normalized()

    assert normalized.arguments == {"on": True, "color": "green"}
