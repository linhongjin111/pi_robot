from __future__ import annotations

from std_msgs.msg import String
from std_srvs.srv import Trigger

from ._ros import Node, rclpy, require_rclpy
from ..core.envelopes import (
    ActionResultEnvelope,
    AssistantStateEnvelope,
    AsrTextEnvelope,
    AudioCaptureEnvelope,
    AudioSegmentEnvelope,
    DialogReplyEnvelope,
    PlaybackStateEnvelope,
)
from ..core.state_machine import (
    AssistantState,
    InvalidTransitionError,
    SessionEvent,
    SessionEventType,
    SessionStateMachine,
)
from ..core.topics import (
    ASSISTANT_ACTION_RESULT_TOPIC,
    ASSISTANT_AUDIO_CAPTURE_TOPIC,
    ASSISTANT_AUDIO_SEGMENT_TOPIC,
    ASSISTANT_ASR_TEXT_TOPIC,
    ASSISTANT_DIALOG_REPLY_TOPIC,
    ASSISTANT_INTERRUPT_PLAYBACK_SERVICE,
    ASSISTANT_PLAYBACK_STATE_TOPIC,
    ASSISTANT_QUERY_STATUS_SERVICE,
    ASSISTANT_STATE_TOPIC,
)


class SessionManagerNode(Node):
    def __init__(self) -> None:
        super().__init__("session_manager_node")
        self._machine = SessionStateMachine()
        self._state_publisher = self.create_publisher(String, ASSISTANT_STATE_TOPIC, 10)
        self._capture_subscription = self.create_subscription(
            String, ASSISTANT_AUDIO_CAPTURE_TOPIC, self._handle_audio_capture, 10
        )
        self._audio_subscription = self.create_subscription(
            String, ASSISTANT_AUDIO_SEGMENT_TOPIC, self._handle_audio_segment, 10
        )
        self._asr_subscription = self.create_subscription(
            String, ASSISTANT_ASR_TEXT_TOPIC, self._handle_asr_text, 10
        )
        self._dialog_subscription = self.create_subscription(
            String, ASSISTANT_DIALOG_REPLY_TOPIC, self._handle_dialog_reply, 10
        )
        self._action_subscription = self.create_subscription(
            String, ASSISTANT_ACTION_RESULT_TOPIC, self._handle_action_result, 10
        )
        self._playback_subscription = self.create_subscription(
            String, ASSISTANT_PLAYBACK_STATE_TOPIC, self._handle_playback_state, 10
        )
        self._interrupt_service = self.create_service(
            Trigger, ASSISTANT_INTERRUPT_PLAYBACK_SERVICE, self._handle_interrupt_playback
        )
        self._query_service = self.create_service(
            Trigger, ASSISTANT_QUERY_STATUS_SERVICE, self._handle_query_status
        )
        self.get_logger().info(f"session_manager_node started in state {self._machine.state.value}")

    def _handle_audio_capture(self, msg: String) -> None:
        envelope = AudioCaptureEnvelope.from_json(msg.data)
        self._dispatch(SessionEventType.START_LISTENING, session_id=envelope.session_id)

    def _handle_audio_segment(self, msg: String) -> None:
        envelope = AudioSegmentEnvelope.from_json(msg.data)
        for event_type in (SessionEventType.END_OF_SPEECH, SessionEventType.START_ASR):
            self._dispatch(event_type, session_id=envelope.session_id)

    def _handle_asr_text(self, msg: String) -> None:
        envelope = AsrTextEnvelope.from_json(msg.data)
        if self._machine.state is AssistantState.IDLE:
            self._dispatch(SessionEventType.START_LISTENING, session_id=envelope.session_id)
            self._dispatch(SessionEventType.END_OF_SPEECH, session_id=envelope.session_id)
            self._dispatch(SessionEventType.START_ASR, session_id=envelope.session_id)
        self._dispatch(SessionEventType.ASR_COMPLETE, session_id=envelope.session_id)

    def _handle_dialog_reply(self, msg: String) -> None:
        envelope = DialogReplyEnvelope.from_json(msg.data)
        self._dispatch(
            SessionEventType.DIALOG_READY,
            session_id=envelope.session_id,
            payload=envelope.to_dialog_reply(),
        )

    def _handle_action_result(self, msg: String) -> None:
        envelope = ActionResultEnvelope.from_json(msg.data)
        event_type = SessionEventType.EXECUTION_COMPLETE if envelope.ok else SessionEventType.EXECUTION_FAILED
        self._dispatch(event_type, session_id=envelope.session_id)

    def _handle_playback_state(self, msg: String) -> None:
        envelope = PlaybackStateEnvelope.from_json(msg.data)
        if envelope.state in {"completed", "failed"}:
            self._dispatch(SessionEventType.PLAYBACK_COMPLETE, session_id=envelope.session_id)

    def _handle_interrupt_playback(
        self, request: Trigger.Request, response: Trigger.Response
    ) -> Trigger.Response:
        del request
        try:
            transition = self._machine.handle(SessionEvent(SessionEventType.INTERRUPT))
        except InvalidTransitionError as exc:
            response.success = False
            response.message = str(exc)
            return response

        self._publish_transition(transition)
        response.success = True
        response.message = f"interrupted -> {transition.state_to.value}"
        return response

    def _handle_query_status(
        self, request: Trigger.Request, response: Trigger.Response
    ) -> Trigger.Response:
        del request
        response.success = True
        response.message = f"state={self._machine.state.value} session_id={self._machine.session_id}"
        return response

    def _dispatch(
        self,
        event_type: SessionEventType,
        *,
        session_id: str | None = None,
        payload: object | None = None,
    ) -> None:
        try:
            transition = self._machine.handle(
                SessionEvent(kind=event_type, session_id=session_id, payload=payload)
            )
        except InvalidTransitionError as exc:
            self.get_logger().debug(f"ignored invalid transition for {event_type.value}: {exc}")
            return
        self._publish_transition(transition)

    def _publish_transition(self, transition) -> None:
        envelope = AssistantStateEnvelope.from_transition(
            session_id=transition.session_id,
            state_from=transition.state_from.value,
            state_to=transition.state_to.value,
            reason=transition.reason,
            payload=transition.payload,
        )
        self._state_publisher.publish(String(data=envelope.to_json()))
        self.get_logger().info(
            f"state_transition session_id={transition.session_id} "
            f"{transition.state_from.value}->{transition.state_to.value} reason={transition.reason}"
        )


def main(args: list[str] | None = None) -> None:
    require_rclpy()
    rclpy.init(args=args)
    node = SessionManagerNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()
