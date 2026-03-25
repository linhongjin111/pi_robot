from __future__ import annotations

from pathlib import Path
from time import monotonic

from std_msgs.msg import String

from ._ros import Node, rclpy, require_rclpy
from ..core.audio import trim_wav_file
from ..core.config import EndpointConfig
from ..core.envelopes import AudioCaptureEnvelope, AudioSegmentEnvelope, now_ms
from ..core.topics import ASSISTANT_AUDIO_CAPTURE_TOPIC, ASSISTANT_AUDIO_SEGMENT_TOPIC


class WakeVadNode(Node):
    def __init__(self) -> None:
        super().__init__("wake_vad_node")
        self._config = EndpointConfig.from_env()
        self._publisher = self.create_publisher(String, ASSISTANT_AUDIO_SEGMENT_TOPIC, 10)
        self._subscription = self.create_subscription(
            String,
            ASSISTANT_AUDIO_CAPTURE_TOPIC,
            self._handle_audio_capture,
            10,
        )
        self._segment_dir = Path(self._config.assistant_log_dir) / "audio" / "segments"
        self._segment_dir.mkdir(parents=True, exist_ok=True)
        self.get_logger().info(
            "wake_vad_node ready; "
            f"topic={ASSISTANT_AUDIO_CAPTURE_TOPIC} threshold={self._config.vad_rms_threshold}"
        )

    def _handle_audio_capture(self, msg: String) -> None:
        capture = AudioCaptureEnvelope.from_json(msg.data)
        segment_path = self._segment_dir / f"{capture.session_id}.wav"
        started = monotonic()

        try:
            trimmed = trim_wav_file(
                capture.file_path,
                str(segment_path),
                frame_ms=self._config.vad_frame_ms,
                rms_threshold=self._config.vad_rms_threshold,
                preroll_ms=self._config.vad_preroll_ms,
                postroll_ms=self._config.vad_postroll_ms,
            )
            target_path = trimmed.output_path
            sample_rate_hz = trimmed.sample_rate_hz
            self.get_logger().info(
                f"vad_segment session_id={capture.session_id} voiced={trimmed.voiced} "
                f"duration_ms={trimmed.trimmed_duration_ms}/{trimmed.original_duration_ms}"
            )
        except Exception as exc:
            target_path = capture.file_path
            sample_rate_hz = capture.sample_rate_hz
            self.get_logger().error(f"VAD trimming failed for {capture.file_path}: {exc}")

        self._publisher.publish(
            String(
                data=AudioSegmentEnvelope(
                    session_id=capture.session_id,
                    file_path=target_path,
                    created_at_ms=now_ms(),
                    session_started_at_ms=capture.session_started_at_ms,
                    language="auto",
                    sample_rate_hz=sample_rate_hz,
                ).to_json()
            )
        )
        self.get_logger().debug(
            f"audio_segment_ready session_id={capture.session_id} "
            f"target={target_path} latency_ms={int((monotonic() - started) * 1000)}"
        )


def main(args: list[str] | None = None) -> None:
    require_rclpy()
    rclpy.init(args=args)
    node = WakeVadNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()
