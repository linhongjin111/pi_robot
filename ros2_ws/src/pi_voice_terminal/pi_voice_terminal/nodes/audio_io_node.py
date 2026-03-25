from __future__ import annotations

import subprocess
from pathlib import Path
from time import monotonic
from uuid import uuid4

from std_msgs.msg import String
from std_srvs.srv import Trigger

from ._ros import Node, rclpy, require_rclpy
from ..core.audio import (
    build_arecord_command,
    build_arecord_raw_capture_command,
    convert_pcm_to_s16_mono,
    write_pcm_wav,
)
from ..core.config import EndpointConfig
from ..core.envelopes import AudioCaptureEnvelope, now_ms
from ..core.topics import ASSISTANT_AUDIO_CAPTURE_TOPIC, ASSISTANT_CAPTURE_AUDIO_SERVICE


class AudioIONode(Node):
    def __init__(self) -> None:
        super().__init__("audio_io_node")
        self._config = EndpointConfig.from_env()
        self._publisher = self.create_publisher(String, ASSISTANT_AUDIO_CAPTURE_TOPIC, 10)
        self._capture_service = self.create_service(
            Trigger,
            ASSISTANT_CAPTURE_AUDIO_SERVICE,
            self._handle_capture_audio,
        )
        self._raw_dir = Path(self._config.assistant_log_dir) / "audio" / "raw"
        self._raw_dir.mkdir(parents=True, exist_ok=True)
        self._busy = False
        self.get_logger().info(
            "audio_io_node ready; "
            f"service={ASSISTANT_CAPTURE_AUDIO_SERVICE} device={self._config.audio_capture_device} "
            f"duration={self._config.audio_capture_seconds}s"
        )

    def _handle_capture_audio(
        self, request: Trigger.Request, response: Trigger.Response
    ) -> Trigger.Response:
        del request
        if self._busy:
            response.success = False
            response.message = "capture already in progress"
            return response

        session_id = uuid4().hex
        session_started_at_ms = now_ms()
        output_path = self._raw_dir / f"{session_id}.wav"
        needs_transform = (
            self._config.audio_capture_source_sample_format != "S16_LE"
            or self._config.audio_capture_source_sample_rate_hz != self._config.audio_sample_rate_hz
            or self._config.audio_capture_source_channels != self._config.audio_channels
            or self._config.audio_capture_channel_select != "left"
        )

        if needs_transform:
            command = build_arecord_raw_capture_command(
                device=self._config.audio_capture_device,
                sample_rate_hz=self._config.audio_capture_source_sample_rate_hz,
                channels=self._config.audio_capture_source_channels,
                duration_s=self._config.audio_capture_seconds,
                sample_format=self._config.audio_capture_source_sample_format,
            )
        else:
            command = build_arecord_command(
                device=self._config.audio_capture_device,
                sample_rate_hz=self._config.audio_sample_rate_hz,
                channels=self._config.audio_channels,
                duration_s=self._config.audio_capture_seconds,
                output_path=str(output_path),
                sample_format=self._config.audio_capture_source_sample_format,
            )

        self._busy = True
        started = monotonic()
        try:
            if needs_transform:
                completed = subprocess.run(
                    command,
                    check=True,
                    stdout=subprocess.PIPE,
                    timeout=max(2, self._config.audio_capture_seconds + 2),
                )
                converted = convert_pcm_to_s16_mono(
                    completed.stdout,
                    input_sample_format=self._config.audio_capture_source_sample_format,
                    input_channels=self._config.audio_capture_source_channels,
                    input_sample_rate_hz=self._config.audio_capture_source_sample_rate_hz,
                    output_sample_rate_hz=self._config.audio_sample_rate_hz,
                    channel_select=self._config.audio_capture_channel_select,
                )
                write_pcm_wav(
                    str(output_path),
                    converted,
                    sample_rate_hz=self._config.audio_sample_rate_hz,
                    channels=self._config.audio_channels,
                )
            else:
                subprocess.run(
                    command,
                    check=True,
                    timeout=max(2, self._config.audio_capture_seconds + 2),
                )
            duration_ms = int((monotonic() - started) * 1000)
        except FileNotFoundError:
            response.success = False
            response.message = "arecord not found inside ros2_app runtime"
            return response
        except subprocess.TimeoutExpired:
            if output_path.exists():
                output_path.unlink()
            response.success = False
            response.message = "audio capture timed out"
            return response
        except subprocess.CalledProcessError as exc:
            if output_path.exists():
                output_path.unlink()
            response.success = False
            response.message = f"audio capture failed with exit code {exc.returncode}"
            return response
        finally:
            self._busy = False

        envelope = AudioCaptureEnvelope(
            session_id=session_id,
            file_path=str(output_path),
            created_at_ms=now_ms(),
            session_started_at_ms=session_started_at_ms,
            duration_ms=duration_ms,
            sample_rate_hz=self._config.audio_sample_rate_hz,
            channels=self._config.audio_channels,
        )
        self._publisher.publish(String(data=envelope.to_json()))
        self.get_logger().info(f"captured_audio session_id={session_id} file={output_path}")
        response.success = True
        response.message = str(output_path)
        return response


def main(args: list[str] | None = None) -> None:
    require_rclpy()
    rclpy.init(args=args)
    node = AudioIONode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()
