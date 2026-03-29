from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from queue import Empty, Queue
from threading import Event, Lock, Thread
from time import monotonic

from std_msgs.msg import String
from std_srvs.srv import Trigger

from ._ros import Node, rclpy, require_rclpy
from ..core.clients import PiperHttpClient
from ..core.config import EndpointConfig
from ..core.envelopes import PlaybackStateEnvelope, TtsRequestEnvelope, now_ms
from ..core.topics import (
    ASSISTANT_INTERRUPT_PLAYBACK_SERVICE,
    ASSISTANT_PLAYBACK_STATE_TOPIC,
    ASSISTANT_TTS_TEXT_TOPIC,
)


class TtsBridgeNode(Node):
    def __init__(self) -> None:
        super().__init__("tts_bridge_node")
        self._config = EndpointConfig.from_env()
        self._client = PiperHttpClient(self._config.piper_base_url)
        self._publisher = self.create_publisher(String, ASSISTANT_PLAYBACK_STATE_TOPIC, 10)
        self._subscription = self.create_subscription(
            String, ASSISTANT_TTS_TEXT_TOPIC, self._handle_tts_text, 10
        )
        self._interrupt_service = self.create_service(
            Trigger,
            ASSISTANT_INTERRUPT_PLAYBACK_SERVICE,
            self._handle_interrupt_playback,
        )
        self._output_dir = Path(self._config.assistant_log_dir) / "tts"
        self._output_dir.mkdir(parents=True, exist_ok=True)

        self._queue: Queue[TtsRequestEnvelope | None] = Queue()
        self._stop_event = Event()
        self._playback_lock = Lock()
        self._playback_process: subprocess.Popen[bytes] | None = None
        self._current_request: TtsRequestEnvelope | None = None
        self._playback_interrupted = Event()
        self._discarded_sessions: dict[str, int] = {}
        self._worker = Thread(target=self._worker_loop, name="tts-bridge-worker", daemon=True)
        self._worker.start()

        self.get_logger().info(
            f"Piper endpoint set to {self._config.piper_base_url}; "
            f"playback_device={self._config.audio_playback_device}"
        )

    def destroy_node(self) -> bool:
        self._stop_event.set()
        self._queue.put(None)
        self._interrupt_playback_process()
        if self._worker.is_alive():
            self._worker.join(timeout=3.0)
        return super().destroy_node()

    def _handle_tts_text(self, msg: String) -> None:
        self._queue.put(TtsRequestEnvelope.from_json(msg.data))

    def _handle_interrupt_playback(
        self, request: Trigger.Request, response: Trigger.Response
    ) -> Trigger.Response:
        del request
        active_request = self._current_request
        if active_request is not None:
            previous_cutoff = self._discarded_sessions.get(active_request.session_id, 0)
            self._discarded_sessions[active_request.session_id] = max(
                previous_cutoff,
                active_request.created_at_ms,
            )
            self._purge_session_queue(active_request.session_id)
        interrupted = self._interrupt_playback_process()
        if interrupted and active_request is not None:
            self._publish_playback_state(
                request=active_request,
                state="interrupted",
                latency_ms=0,
            )
        response.success = interrupted
        response.message = "playback interrupted" if interrupted else "no playback process"
        return response

    def _worker_loop(self) -> None:
        while not self._stop_event.is_set():
            request = self._queue.get()
            if request is None:
                return
            if self._should_discard_request(request):
                continue
            try:
                self._play_request(request)
            except Exception as exc:
                self.get_logger().error(f"TTS failed: {exc}")
                self._publish_playback_state(
                    request=request,
                    state="failed",
                    latency_ms=0,
                    error=str(exc),
                )

    def _play_request(self, request: TtsRequestEnvelope) -> None:
        self._current_request = request
        try:
            if not request.text.strip():
                self._publish_playback_state(
                    request=request,
                    state="completed" if request.is_final_chunk else "chunk_completed",
                    latency_ms=0,
                )
                return

            started = monotonic()
            playback_available = self._config.playback_enabled and bool(shutil.which("aplay"))
            raw_audio_path = self._output_dir / f"{request.session_id}-{request.created_at_ms}.s16le"
            if playback_available:
                try:
                    self._stream_tts_to_playback(
                        request=request,
                        audio_path=raw_audio_path,
                        started=started,
                    )
                    self._publish_playback_state(
                        request=request,
                        state="completed" if request.is_final_chunk else "chunk_completed",
                        latency_ms=int((monotonic() - started) * 1000),
                        audio_path=str(raw_audio_path),
                    )
                    return
                except Exception as exc:
                    self.get_logger().warning(f"streaming TTS failed, fallback to wav: {exc}")

            audio_path = self._output_dir / f"{request.session_id}-{request.created_at_ms}.wav"
            synthesis = self._client.synthesize(request.text, voice=request.voice)
            audio_path.write_bytes(synthesis.audio)
            self._publish_playback_state(
                request=request,
                state="synthesized",
                latency_ms=int((monotonic() - started) * 1000),
                audio_path=str(audio_path),
            )
            if playback_available:
                self._play_wav_file(request=request, audio_path=audio_path, started=started)
            self._publish_playback_state(
                request=request,
                state="completed" if request.is_final_chunk else "chunk_completed",
                latency_ms=int((monotonic() - started) * 1000),
                audio_path=str(audio_path),
            )
        finally:
            self._current_request = None

    def _stream_tts_to_playback(
        self,
        *,
        request: TtsRequestEnvelope,
        audio_path: Path,
        started: float,
    ) -> None:
        sample_rate_hz: int | None = None
        playback_process: subprocess.Popen[bytes] | None = None
        synthesized_published = False
        playing_published = False

        with audio_path.open("wb") as raw_audio_file:
            for event in self._client.stream_synthesize(request.text, voice=request.voice):
                if request.session_id in self._discarded_sessions:
                    raise RuntimeError("playback discarded")
                if event.kind == "start":
                    sample_rate_hz = event.sample_rate_hz or 22050
                    if not synthesized_published:
                        self._publish_playback_state(
                            request=request,
                            state="synthesized",
                            latency_ms=int((monotonic() - started) * 1000),
                            audio_path=str(audio_path),
                        )
                        synthesized_published = True
                    continue

                if event.kind == "audio":
                    if sample_rate_hz is None:
                        sample_rate_hz = 22050
                    if playback_process is None:
                        playback_process = subprocess.Popen(
                            [
                                "aplay",
                                "-q",
                                "-D",
                                self._config.audio_playback_device,
                                "-t",
                                "raw",
                                "-f",
                                "S16_LE",
                                "-r",
                                str(sample_rate_hz),
                            ],
                            stdin=subprocess.PIPE,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                        )
                        with self._playback_lock:
                            self._playback_process = playback_process
                            self._playback_interrupted.clear()
                        if not playing_published:
                            self._publish_playback_state(
                                request=request,
                                state="playing",
                                latency_ms=int((monotonic() - started) * 1000),
                                audio_path=str(audio_path),
                            )
                            playing_published = True
                    raw_audio_file.write(event.audio)
                    raw_audio_file.flush()
                    if playback_process.stdin is None:
                        raise RuntimeError("aplay stdin unavailable")
                    playback_process.stdin.write(event.audio)
                    playback_process.stdin.flush()
                    continue

                if event.kind == "end":
                    break

        if playback_process is not None:
            if playback_process.stdin is not None:
                playback_process.stdin.close()
            try:
                return_code = playback_process.wait(timeout=max(10, min(120, len(request.text) * 2)))
            except subprocess.TimeoutExpired as exc:
                self._interrupt_playback_process()
                raise RuntimeError("playback timed out") from exc
            finally:
                with self._playback_lock:
                    if self._playback_process is playback_process:
                        self._playback_process = None

            if return_code != 0:
                if self._playback_interrupted.is_set():
                    raise RuntimeError("playback interrupted")
                raise RuntimeError(f"aplay exited with code {return_code}")

    def _play_wav_file(
        self,
        *,
        request: TtsRequestEnvelope,
        audio_path: Path,
        started: float,
    ) -> None:
        self._publish_playback_state(
            request=request,
            state="playing",
            latency_ms=int((monotonic() - started) * 1000),
            audio_path=str(audio_path),
        )
        process = subprocess.Popen(
            ["aplay", "-q", "-D", self._config.audio_playback_device, str(audio_path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        with self._playback_lock:
            self._playback_process = process
            self._playback_interrupted.clear()
        try:
            return_code = process.wait(timeout=max(10, min(120, len(request.text) * 2)))
        except subprocess.TimeoutExpired as exc:
            self._interrupt_playback_process()
            raise RuntimeError("playback timed out") from exc
        finally:
            with self._playback_lock:
                if self._playback_process is process:
                    self._playback_process = None

        if return_code != 0:
            if self._playback_interrupted.is_set():
                raise RuntimeError("playback interrupted")
            raise RuntimeError(f"aplay exited with code {return_code}")

    def _purge_session_queue(self, session_id: str) -> None:
        kept: list[TtsRequestEnvelope | None] = []
        while True:
            try:
                item = self._queue.get_nowait()
            except Empty:
                break
            if item is None or item.session_id != session_id:
                kept.append(item)
        for item in kept:
            self._queue.put(item)

    def _should_discard_request(self, request: TtsRequestEnvelope) -> bool:
        cutoff = self._discarded_sessions.get(request.session_id)
        if cutoff is None:
            return False
        if request.created_at_ms <= cutoff:
            return True
        self._discarded_sessions.pop(request.session_id, None)
        return False

    def _interrupt_playback_process(self) -> bool:
        with self._playback_lock:
            process = self._playback_process
            if process is None:
                return False
            self._playback_interrupted.set()
            process.terminate()
        try:
            process.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=1.0)
        return True

    def _publish_playback_state(
        self,
        *,
        request: TtsRequestEnvelope,
        state: str,
        latency_ms: int,
        audio_path: str | None = None,
        error: str | None = None,
    ) -> None:
        self._publisher.publish(
            String(
                data=PlaybackStateEnvelope(
                    session_id=request.session_id,
                    state=state,
                    created_at_ms=now_ms(),
                    session_started_at_ms=request.session_started_at_ms,
                    latency_ms=latency_ms,
                    audio_path=audio_path,
                    error=error,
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
