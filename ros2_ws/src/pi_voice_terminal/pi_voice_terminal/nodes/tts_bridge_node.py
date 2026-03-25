from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from time import monotonic

from std_msgs.msg import String

from ._ros import Node, rclpy, require_rclpy
from ..core.clients import PiperHttpClient
from ..core.config import EndpointConfig
from ..core.envelopes import PlaybackStateEnvelope, TtsRequestEnvelope, now_ms
from ..core.topics import ASSISTANT_PLAYBACK_STATE_TOPIC, ASSISTANT_TTS_TEXT_TOPIC


class TtsBridgeNode(Node):
    def __init__(self) -> None:
        super().__init__("tts_bridge_node")
        self._config = EndpointConfig.from_env()
        self._client = PiperHttpClient(self._config.piper_base_url)
        self._publisher = self.create_publisher(String, ASSISTANT_PLAYBACK_STATE_TOPIC, 10)
        self._subscription = self.create_subscription(
            String, ASSISTANT_TTS_TEXT_TOPIC, self._handle_tts_text, 10
        )
        self._output_dir = Path(self._config.assistant_log_dir) / "tts"
        self._output_dir.mkdir(parents=True, exist_ok=True)
        self.get_logger().info(
            f"Piper endpoint set to {self._config.piper_base_url}; "
            f"playback_device={self._config.audio_playback_device}"
        )

    def _handle_tts_text(self, msg: String) -> None:
        request = TtsRequestEnvelope.from_json(msg.data)
        started = monotonic()
        try:
            synthesis = self._client.synthesize(request.text, voice=request.voice)
            audio_path = self._output_dir / f"{request.session_id}-{request.created_at_ms}.wav"
            audio_path.write_bytes(synthesis.audio)
            self._publisher.publish(
                String(
                    data=PlaybackStateEnvelope(
                        session_id=request.session_id,
                        state="synthesized",
                        created_at_ms=now_ms(),
                        session_started_at_ms=request.session_started_at_ms,
                        latency_ms=int((monotonic() - started) * 1000),
                        audio_path=str(audio_path),
                    ).to_json()
                )
            )

            if self._config.playback_enabled and shutil.which("aplay"):
                self._publisher.publish(
                    String(
                        data=PlaybackStateEnvelope(
                            session_id=request.session_id,
                            state="playing",
                            created_at_ms=now_ms(),
                            session_started_at_ms=request.session_started_at_ms,
                            latency_ms=int((monotonic() - started) * 1000),
                            audio_path=str(audio_path),
                        ).to_json()
                    )
                )
                subprocess.run(
                    ["aplay", "-q", "-D", self._config.audio_playback_device, str(audio_path)],
                    check=True,
                    timeout=max(10, min(120, len(request.text) * 2)),
                )

            self._publisher.publish(
                String(
                    data=PlaybackStateEnvelope(
                        session_id=request.session_id,
                        state="completed",
                        created_at_ms=now_ms(),
                        session_started_at_ms=request.session_started_at_ms,
                        latency_ms=int((monotonic() - started) * 1000),
                        audio_path=str(audio_path),
                    ).to_json()
                )
            )
        except Exception as exc:
            self.get_logger().error(f"TTS failed: {exc}")
            self._publisher.publish(
                String(
                    data=PlaybackStateEnvelope(
                        session_id=request.session_id,
                        state="failed",
                        created_at_ms=now_ms(),
                        session_started_at_ms=request.session_started_at_ms,
                        latency_ms=int((monotonic() - started) * 1000),
                        error=str(exc),
                    ).to_json()
                )
            )


def main(args: list[str] | None = None) -> None:
    require_rclpy()
    rclpy.init(args=args)
    node = TtsBridgeNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()
