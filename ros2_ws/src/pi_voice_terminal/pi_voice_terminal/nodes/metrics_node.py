from __future__ import annotations

import json
import os
import resource
from time import monotonic

from std_msgs.msg import String

from ._ros import Node, rclpy, require_rclpy
from ..core.envelopes import (
    ActionResultEnvelope,
    AsrTextEnvelope,
    AudioCaptureEnvelope,
    AudioSegmentEnvelope,
    DialogChunkEnvelope,
    DialogReplyEnvelope,
    PlaybackStateEnvelope,
)
from ..core.topics import (
    ASSISTANT_ACTION_RESULT_TOPIC,
    ASSISTANT_AUDIO_CAPTURE_TOPIC,
    ASSISTANT_ASR_TEXT_TOPIC,
    ASSISTANT_AUDIO_SEGMENT_TOPIC,
    ASSISTANT_DIALOG_CHUNK_TOPIC,
    ASSISTANT_DIALOG_REPLY_TOPIC,
    ASSISTANT_PLAYBACK_STATE_TOPIC,
    ASSISTANT_WAKE_EVENT_TOPIC,
)


class MetricsNode(Node):
    def __init__(self) -> None:
        super().__init__("metrics_node")
        self._started_at = monotonic()
        self._capture_subscription = self.create_subscription(
            String, ASSISTANT_AUDIO_CAPTURE_TOPIC, self._handle_audio_capture, 10
        )
        self._audio_subscription = self.create_subscription(
            String, ASSISTANT_AUDIO_SEGMENT_TOPIC, self._handle_audio_segment, 10
        )
        self._asr_subscription = self.create_subscription(
            String, ASSISTANT_ASR_TEXT_TOPIC, self._handle_asr_text, 10
        )
        self._wake_subscription = self.create_subscription(
            String, ASSISTANT_WAKE_EVENT_TOPIC, self._handle_wake_event, 10
        )
        self._dialog_subscription = self.create_subscription(
            String, ASSISTANT_DIALOG_REPLY_TOPIC, self._handle_dialog_reply, 10
        )
        self._dialog_chunk_subscription = self.create_subscription(
            String, ASSISTANT_DIALOG_CHUNK_TOPIC, self._handle_dialog_chunk, 10
        )
        self._action_subscription = self.create_subscription(
            String, ASSISTANT_ACTION_RESULT_TOPIC, self._handle_action_result, 10
        )
        self._playback_subscription = self.create_subscription(
            String, ASSISTANT_PLAYBACK_STATE_TOPIC, self._handle_playback_state, 10
        )
        self._timer = self.create_timer(10.0, self._emit_health)
        self.get_logger().info("metrics_node initialized.")

    def _handle_audio_capture(self, msg: String) -> None:
        envelope = AudioCaptureEnvelope.from_json(msg.data)
        self._log_metric(
            {
                "metric": "audio_capture",
                "session_id": envelope.session_id,
                "duration_ms": envelope.duration_ms,
                "sample_rate_hz": envelope.sample_rate_hz,
                "channels": envelope.channels,
                "file_path": envelope.file_path,
            }
        )

    def _emit_health(self) -> None:
        uptime = monotonic() - self._started_at
        rss_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        loadavg = os.getloadavg()
        self.get_logger().info(
            json.dumps(
                {
                    "metric": "heartbeat",
                    "uptime_s": round(uptime, 1),
                    "rss_kb": rss_kb,
                    "loadavg_1m": round(loadavg[0], 2),
                    "loadavg_5m": round(loadavg[1], 2),
                    "loadavg_15m": round(loadavg[2], 2),
                },
                ensure_ascii=False,
            )
        )

    def _handle_audio_segment(self, msg: String) -> None:
        envelope = AudioSegmentEnvelope.from_json(msg.data)
        self._log_metric(
            {
                "metric": "audio_segment",
                "session_id": envelope.session_id,
                "sample_rate_hz": envelope.sample_rate_hz,
                "file_path": envelope.file_path,
            }
        )

    def _handle_asr_text(self, msg: String) -> None:
        envelope = AsrTextEnvelope.from_json(msg.data)
        self._log_metric(
            {
                "metric": "asr",
                "session_id": envelope.session_id,
                "latency_ms": envelope.latency_ms,
                "text_chars": len(envelope.text),
                "error": envelope.error,
            }
        )

    def _handle_wake_event(self, msg: String) -> None:
        envelope = AsrTextEnvelope.from_json(msg.data)
        self._log_metric(
            {
                "metric": "wake_word",
                "session_id": envelope.session_id,
                "wake_phrase": envelope.wake_phrase,
                "trigger": envelope.trigger,
                "text_chars": len(envelope.text),
            }
        )

    def _handle_dialog_reply(self, msg: String) -> None:
        envelope = DialogReplyEnvelope.from_json(msg.data)
        self._log_metric(
            {
                "metric": "dialog",
                "session_id": envelope.session_id,
                "latency_ms": envelope.latency_ms,
                "action_count": len(envelope.actions),
                "provider": envelope.provider,
                "fallback_reason": envelope.fallback_reason,
                "error_code": envelope.error_code,
                "error": envelope.error,
            }
        )

    def _handle_dialog_chunk(self, msg: String) -> None:
        envelope = DialogChunkEnvelope.from_json(msg.data)
        self._log_metric(
            {
                "metric": "dialog_chunk",
                "session_id": envelope.session_id,
                "chunk_index": envelope.chunk_index,
                "text_chars": len(envelope.text),
                "is_final_chunk": envelope.is_final_chunk,
            }
        )

    def _handle_action_result(self, msg: String) -> None:
        envelope = ActionResultEnvelope.from_json(msg.data)
        self._log_metric(
            {
                "metric": "action_execution",
                "session_id": envelope.session_id,
                "latency_ms": envelope.latency_ms,
                "ok": envelope.ok,
                "receipts": envelope.receipts,
                "error": envelope.error,
                "source": envelope.source,
            }
        )

    def _handle_playback_state(self, msg: String) -> None:
        envelope = PlaybackStateEnvelope.from_json(msg.data)
        payload = {
            "metric": "playback",
            "session_id": envelope.session_id,
            "state": envelope.state,
            "latency_ms": envelope.latency_ms,
            "audio_path": envelope.audio_path,
            "error": envelope.error,
            "provider": envelope.provider,
            "text_chars": envelope.text_chars,
            "sample_rate_hz": envelope.sample_rate_hz,
            "chunk_sequence": envelope.chunk_sequence,
        }
        if envelope.state == "completed":
            payload["end_to_end_ms"] = envelope.created_at_ms - envelope.session_started_at_ms
        self._log_metric(payload)

    def _log_metric(self, payload: dict[str, object]) -> None:
        self.get_logger().info(json.dumps(payload, ensure_ascii=False))


def main(args: list[str] | None = None) -> None:
    require_rclpy()
    rclpy.init(args=args)
    node = MetricsNode()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()
