from __future__ import annotations

from time import monotonic

from std_msgs.msg import String

from ._ros import Node, rclpy, require_rclpy
from ..core.clients import WhisperHttpClient
from ..core.config import EndpointConfig
from ..core.envelopes import AsrTextEnvelope, AudioSegmentEnvelope, now_ms
from ..core.topics import ASSISTANT_ASR_TEXT_TOPIC, ASSISTANT_AUDIO_SEGMENT_TOPIC


class AsrBridgeNode(Node):
    def __init__(self) -> None:
        super().__init__("asr_bridge_node")
        self._config = EndpointConfig.from_env()
        self._client = WhisperHttpClient(self._config.whisper_base_url)
        self._publisher = self.create_publisher(String, ASSISTANT_ASR_TEXT_TOPIC, 10)
        self._subscription = self.create_subscription(
            String, ASSISTANT_AUDIO_SEGMENT_TOPIC, self._handle_audio_segment, 10
        )
        self.get_logger().info(f"whisper endpoint set to {self._config.whisper_base_url}")

    def _handle_audio_segment(self, msg: String) -> None:
        segment = AudioSegmentEnvelope.from_json(msg.data)
        started = monotonic()
        try:
            result = self._client.transcribe_file(segment.file_path, language=segment.language)
            error = None
        except Exception as exc:
            result = None
            error = str(exc)
            self.get_logger().error(f"ASR failed for {segment.file_path}: {exc}")

        envelope = AsrTextEnvelope(
            session_id=segment.session_id,
            text=result.text if result else "",
            created_at_ms=now_ms(),
            session_started_at_ms=segment.session_started_at_ms,
            latency_ms=int((monotonic() - started) * 1000),
            source_file=segment.file_path,
            language=result.language if result else segment.language,
            error=error,
        )
        self._publisher.publish(String(data=envelope.to_json()))


def main(args: list[str] | None = None) -> None:
    require_rclpy()
    rclpy.init(args=args)
    node = AsrBridgeNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()
