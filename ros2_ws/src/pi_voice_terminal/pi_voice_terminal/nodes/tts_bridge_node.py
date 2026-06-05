from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from queue import Empty, Queue
from threading import Condition, Event, Lock, Thread
from time import monotonic
from typing import Iterator

from std_msgs.msg import String
from std_srvs.srv import Trigger

from ._ros import Node, rclpy, require_rclpy
from ..core.clients import PiperHttpClient, PiperStreamEvent, QwenTtsClient
from ..core.config import EndpointConfig
from ..core.envelopes import PlaybackStateEnvelope, TtsRequestEnvelope, now_ms
from ..core.topics import (
    ASSISTANT_INTERRUPT_PLAYBACK_SERVICE,
    ASSISTANT_PLAYBACK_STATE_TOPIC,
    ASSISTANT_TTS_TEXT_TOPIC,
)


@dataclass
class _ContinuousPlayback:
    process: subprocess.Popen[bytes]
    sample_rate_hz: int
    audio_queue: Queue[bytes | None]
    writer_thread: Thread | None = None
    return_code: int | None = None
    error: Exception | None = None


@dataclass
class _StreamingAudioEvent:
    kind: str
    provider: str | None = None
    audio: bytes = b""
    sample_rate_hz: int | None = None
    error: str | None = None


@dataclass
class _StreamingTtsChunk:
    sequence: int
    request: TtsRequestEnvelope
    audio_path: Path
    started: float
    events: Queue[_StreamingAudioEvent] = field(default_factory=Queue)
    synthesis_thread: Thread | None = None
    error: Exception | None = None
    sample_rate_hz: int | None = None
    provider_name: str | None = None
    task_started_published: bool = False
    audio_ready_published: bool = False
    playing_published: bool = False
    finished: bool = False


@dataclass
class _StreamingTtsSession:
    session_id: str
    condition: Condition = field(default_factory=Condition)
    chunks: dict[int, _StreamingTtsChunk] = field(default_factory=dict)
    next_sequence: int = 1
    next_to_play: int = 1
    final_request: TtsRequestEnvelope | None = None
    final_started: float | None = None
    final_sequence: int | None = None
    playback_thread: Thread | None = None
    stopped: bool = False


class TtsBridgeNode(Node):
    def __init__(self) -> None:
        super().__init__("tts_bridge_node")
        self._config = EndpointConfig.from_env()
        self._piper_client = PiperHttpClient(self._config.piper_base_url)
        self._client = self._build_primary_tts_client()
        self._fallback_client = self._piper_client if self._client is not self._piper_client else None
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
        self._continuous_playbacks: dict[str, _ContinuousPlayback] = {}
        self._continuous_session_id: str | None = None
        self._streaming_sessions: dict[str, _StreamingTtsSession] = {}
        self._streaming_sessions_lock = Lock()
        self._current_request: TtsRequestEnvelope | None = None
        self._playback_interrupted = Event()
        self._discarded_sessions: dict[str, int] = {}
        self._worker = Thread(target=self._worker_loop, name="tts-bridge-worker", daemon=True)
        self._worker.start()

        self.get_logger().info(
            f"Piper endpoint set to {self._config.piper_base_url}; "
            f"tts_provider={self._config.tts_provider}; "
            f"playback_device={self._config.audio_playback_device}"
        )

    def _build_primary_tts_client(self):
        if self._config.tts_provider == "qwen":
            try:
                return QwenTtsClient(
                    self._config.qwen_tts_base_ws_url,
                    api_key=self._config.qwen_tts_api_key or "",
                    model=self._config.qwen_tts_model,
                    voice=self._config.qwen_tts_voice,
                    sample_rate_hz=self._config.qwen_tts_sample_rate_hz,
                    audio_format=self._config.qwen_tts_audio_format,
                    timeout_s=self._config.qwen_tts_timeout_s,
                )
            except Exception as exc:
                self.get_logger().warning(f"Qwen TTS unavailable, using local Piper: {exc}")
        return self._piper_client

    def destroy_node(self) -> bool:
        self._stop_event.set()
        self._queue.put(None)
        self._stop_streaming_sessions(timeout_s=1.0)
        self._interrupt_playback_process()
        for session_id in tuple(self._continuous_playbacks):
            self._close_continuous_playback(session_id, timeout_s=1.0)
        if self._worker.is_alive():
            self._worker.join(timeout=3.0)
        return super().destroy_node()

    def _stream_synthesize_with_fallback(
        self,
        text: str,
        *,
        voice: str | None,
    ) -> Iterator[tuple[str, PiperStreamEvent]]:
        emitted_audio = False
        try:
            for event in self._client.stream_synthesize(text, voice=voice):
                if event.kind == "audio":
                    emitted_audio = True
                yield "primary", event
            return
        except Exception as exc:
            if self._fallback_client is None or emitted_audio:
                raise
            self.get_logger().warning(f"primary TTS failed before audio, fallback to Piper: {exc}")
        for event in self._fallback_client.stream_synthesize(text, voice=voice):
            yield "fallback", event

    def _synthesize_with_fallback(self, text: str, *, voice: str | None):
        try:
            return self._client.synthesize(text, voice=voice)
        except Exception as exc:
            if self._fallback_client is None:
                raise
            self.get_logger().warning(f"primary TTS synthesize failed, fallback to Piper: {exc}")
            return self._fallback_client.synthesize(text, voice=voice)

    def _handle_tts_text(self, msg: String) -> None:
        self._queue.put(TtsRequestEnvelope.from_json(msg.data))

    def _handle_interrupt_playback(
        self, request: Trigger.Request, response: Trigger.Response
    ) -> Trigger.Response:
        del request
        active_request = self._current_request
        active_session_id = active_request.session_id if active_request is not None else None
        if active_session_id is None:
            active_session_id = self._continuous_session_id
        if active_session_id is None:
            active_session_id = self._first_streaming_session_id()
        if active_session_id is not None:
            active_created_at_ms = active_request.created_at_ms if active_request is not None else now_ms()
            previous_cutoff = self._discarded_sessions.get(active_session_id, 0)
            self._discarded_sessions[active_session_id] = max(
                previous_cutoff,
                active_created_at_ms,
            )
            self._purge_session_queue(active_session_id)
            self._discard_streaming_session(active_session_id)
            self._discard_continuous_playback(active_session_id)
            if self._continuous_session_id == active_session_id:
                self._continuous_session_id = None
        else:
            self._stop_streaming_sessions(timeout_s=0.2)
            for session_id in tuple(self._continuous_playbacks):
                self._discard_continuous_playback(session_id)
            self._continuous_session_id = None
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
            if request.audio_path:
                self._play_prebuilt_audio_request(request)
                return

            if not request.text.strip():
                if request.is_final_chunk and request.session_id in self._streaming_sessions:
                    self._mark_streaming_session_final(request=request, started=monotonic())
                    return
                if request.is_final_chunk and request.session_id in self._continuous_playbacks:
                    self._finalize_continuous_playback(request=request, started=monotonic())
                    return
                self._publish_playback_state(
                    request=request,
                    state="completed" if request.is_final_chunk else "chunk_completed",
                    latency_ms=0,
                )
                return

            started = monotonic()
            playback_available = self._config.playback_enabled and bool(shutil.which("aplay"))
            raw_audio_path = self._output_dir / f"{request.session_id}-{request.created_at_ms}.s16le"
            if playback_available and (
                not request.is_final_chunk or request.session_id in self._streaming_sessions
            ):
                self._enqueue_streaming_tts_chunk(
                    request=request,
                    audio_path=raw_audio_path,
                    started=started,
                )
                if request.is_final_chunk:
                    self._mark_streaming_session_final(request=request, started=started)
                return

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

            synthesis = self._synthesize_with_fallback(request.text, voice=request.voice)
            is_raw_pcm = self._is_raw_pcm_content_type(synthesis.content_type)
            sample_rate_hz = getattr(self._config, "qwen_tts_sample_rate_hz", 22050)
            audio_path = self._output_dir / (
                f"{request.session_id}-{request.created_at_ms}"
                f"{'.s16le' if is_raw_pcm else '.wav'}"
            )
            audio_path.write_bytes(synthesis.audio)
            self._publish_playback_state(
                request=request,
                state="synthesized",
                latency_ms=int((monotonic() - started) * 1000),
                audio_path=str(audio_path),
                sample_rate_hz=sample_rate_hz if is_raw_pcm else None,
            )
            if playback_available:
                if is_raw_pcm:
                    self._play_raw_audio_file(
                        request=request,
                        audio_path=audio_path,
                        started=started,
                        sample_rate_hz=sample_rate_hz,
                    )
                else:
                    self._play_wav_file(request=request, audio_path=audio_path, started=started)
            self._publish_playback_state(
                request=request,
                state="completed" if request.is_final_chunk else "chunk_completed",
                latency_ms=int((monotonic() - started) * 1000),
                audio_path=str(audio_path),
                sample_rate_hz=sample_rate_hz if is_raw_pcm else None,
            )
        finally:
            self._current_request = None

    @staticmethod
    def _is_raw_pcm_content_type(content_type: str) -> bool:
        normalized = (content_type or "").lower()
        return "pcm" in normalized and "wav" not in normalized and "wave" not in normalized

    def _play_prebuilt_audio_request(self, request: TtsRequestEnvelope) -> None:
        started = monotonic()
        audio_path = Path(request.audio_path or "")
        if not audio_path.is_file():
            raise FileNotFoundError(str(audio_path))
        self._publish_playback_state(
            request=request,
            state="synthesized",
            latency_ms=0,
            audio_path=str(audio_path),
        )
        if self._config.playback_enabled and shutil.which("aplay"):
            self._play_wav_file(request=request, audio_path=audio_path, started=started)
        self._publish_playback_state(
            request=request,
            state="completed",
            latency_ms=int((monotonic() - started) * 1000),
            audio_path=str(audio_path),
        )

    def _enqueue_streaming_tts_chunk(
        self,
        *,
        request: TtsRequestEnvelope,
        audio_path: Path,
        started: float,
    ) -> None:
        session = self._get_or_create_streaming_session(request.session_id)
        with session.condition:
            sequence = session.next_sequence
            session.next_sequence += 1
            chunk = _StreamingTtsChunk(
                sequence=sequence,
                request=request,
                audio_path=audio_path,
                started=started,
            )
            session.chunks[sequence] = chunk
            if request.is_final_chunk:
                session.final_request = request
                session.final_started = started
                session.final_sequence = sequence
            chunk.synthesis_thread = Thread(
                target=self._synthesize_streaming_chunk,
                name=f"tts-synth-{request.session_id[:8]}-{sequence}",
                args=(session, chunk),
                daemon=True,
            )
            chunk.synthesis_thread.start()
            session.condition.notify_all()

    def _get_or_create_streaming_session(self, session_id: str) -> _StreamingTtsSession:
        with self._streaming_sessions_lock:
            session = self._streaming_sessions.get(session_id)
            if session is not None:
                return session
            session = _StreamingTtsSession(session_id=session_id)
            session.playback_thread = Thread(
                target=self._streaming_playback_loop,
                name=f"tts-stream-playback-{session_id[:8]}",
                args=(session,),
                daemon=True,
            )
            self._streaming_sessions[session_id] = session
            session.playback_thread.start()
            return session

    def _mark_streaming_session_final(self, *, request: TtsRequestEnvelope, started: float) -> None:
        session = self._get_or_create_streaming_session(request.session_id)
        with session.condition:
            session.final_request = request
            session.final_started = started
            session.final_sequence = session.next_sequence - 1
            session.condition.notify_all()

    def _synthesize_streaming_chunk(
        self,
        session: _StreamingTtsSession,
        chunk: _StreamingTtsChunk,
    ) -> None:
        try:
            with chunk.audio_path.open("wb") as raw_audio_file:
                for provider_name, event in self._stream_synthesize_with_fallback(
                    chunk.request.text,
                    voice=chunk.request.voice,
                ):
                    if session.stopped or chunk.request.session_id in self._discarded_sessions:
                        raise RuntimeError("playback discarded")
                    if event.kind == "start":
                        chunk.provider_name = provider_name
                        chunk.sample_rate_hz = event.sample_rate_hz or 22050
                        if not chunk.task_started_published:
                            self._publish_playback_state(
                                request=chunk.request,
                                state="tts_task_started",
                                latency_ms=int((monotonic() - chunk.started) * 1000),
                                audio_path=str(chunk.audio_path),
                                provider=provider_name,
                                sample_rate_hz=chunk.sample_rate_hz,
                                chunk_sequence=chunk.sequence,
                            )
                            chunk.task_started_published = True
                        chunk.events.put(
                            _StreamingAudioEvent(
                                kind="task_started",
                                provider=provider_name,
                                sample_rate_hz=chunk.sample_rate_hz,
                            )
                        )
                        continue
                    if event.kind == "audio":
                        chunk.provider_name = provider_name
                        if chunk.sample_rate_hz is None:
                            chunk.sample_rate_hz = event.sample_rate_hz or 22050
                        raw_audio_file.write(event.audio)
                        raw_audio_file.flush()
                        if not chunk.audio_ready_published:
                            self._publish_playback_state(
                                request=chunk.request,
                                state="tts_first_audio",
                                latency_ms=int((monotonic() - chunk.started) * 1000),
                                audio_path=str(chunk.audio_path),
                                provider=provider_name,
                                sample_rate_hz=chunk.sample_rate_hz,
                                chunk_sequence=chunk.sequence,
                            )
                            chunk.audio_ready_published = True
                        chunk.events.put(
                            _StreamingAudioEvent(
                                kind="audio",
                                provider=provider_name,
                                audio=event.audio,
                                sample_rate_hz=chunk.sample_rate_hz,
                            )
                        )
                        continue
                    if event.kind == "end":
                        chunk.events.put(
                            _StreamingAudioEvent(
                                kind="end",
                                provider=provider_name,
                                sample_rate_hz=chunk.sample_rate_hz,
                            )
                        )
                        return
            chunk.events.put(
                _StreamingAudioEvent(
                    kind="end",
                    provider=chunk.provider_name,
                    sample_rate_hz=chunk.sample_rate_hz,
                )
            )
        except Exception as exc:
            chunk.error = exc
            chunk.events.put(_StreamingAudioEvent(kind="error", error=str(exc)))

    def _streaming_playback_loop(self, session: _StreamingTtsSession) -> None:
        try:
            while not self._stop_event.is_set() and not session.stopped:
                chunk = self._wait_for_next_streaming_chunk(session)
                if chunk is None:
                    break
                self._play_streaming_chunk(session=session, chunk=chunk)
                with session.condition:
                    session.chunks.pop(chunk.sequence, None)
                    session.next_to_play += 1
                    session.condition.notify_all()
                    if (
                        session.final_sequence is not None
                        and session.next_to_play > session.final_sequence
                    ):
                        break
            self._finish_streaming_session(session)
        except Exception as exc:
            request = session.final_request
            if request is None:
                request = self._first_chunk_request(session)
            if request is not None:
                self.get_logger().error(f"streaming TTS playback failed: {exc}")
                self._publish_playback_state(
                    request=request,
                    state="failed",
                    latency_ms=0,
                    error=str(exc),
                )
        finally:
            with self._streaming_sessions_lock:
                current = self._streaming_sessions.get(session.session_id)
                if current is session:
                    self._streaming_sessions.pop(session.session_id, None)

    def _wait_for_next_streaming_chunk(
        self,
        session: _StreamingTtsSession,
    ) -> _StreamingTtsChunk | None:
        with session.condition:
            while not self._stop_event.is_set() and not session.stopped:
                chunk = session.chunks.get(session.next_to_play)
                if chunk is not None:
                    return chunk
                if (
                    session.final_sequence is not None
                    and session.next_to_play > session.final_sequence
                ):
                    return None
                session.condition.wait(timeout=0.2)
        return None

    def _play_streaming_chunk(
        self,
        *,
        session: _StreamingTtsSession,
        chunk: _StreamingTtsChunk,
    ) -> None:
        while not self._stop_event.is_set() and not session.stopped:
            event = chunk.events.get()
            if event.kind == "task_started":
                chunk.sample_rate_hz = event.sample_rate_hz or chunk.sample_rate_hz or 22050
                chunk.provider_name = event.provider or chunk.provider_name
                if not chunk.task_started_published:
                    self._publish_playback_state(
                        request=chunk.request,
                        state="tts_task_started",
                        latency_ms=int((monotonic() - chunk.started) * 1000),
                        audio_path=str(chunk.audio_path),
                        provider=chunk.provider_name,
                        sample_rate_hz=chunk.sample_rate_hz,
                        chunk_sequence=chunk.sequence,
                    )
                    chunk.task_started_published = True
                continue

            if event.kind == "audio":
                if not chunk.audio_ready_published:
                    self._publish_playback_state(
                        request=chunk.request,
                        state="tts_first_audio",
                        latency_ms=int((monotonic() - chunk.started) * 1000),
                        audio_path=str(chunk.audio_path),
                        provider=event.provider or chunk.provider_name,
                        sample_rate_hz=event.sample_rate_hz or chunk.sample_rate_hz,
                        chunk_sequence=chunk.sequence,
                    )
                    chunk.audio_ready_published = True
                playback_process = self._get_or_start_continuous_playback(
                    request=chunk.request,
                    sample_rate_hz=event.sample_rate_hz or chunk.sample_rate_hz or 22050,
                )
                if playback_process.stdin is None:
                    raise RuntimeError("aplay stdin unavailable")
                playback = self._continuous_playbacks[chunk.request.session_id]
                playback.audio_queue.put(event.audio)
                if not chunk.playing_published:
                    state = "playing" if chunk.sequence == 1 else "chunk_playing"
                    self._publish_playback_state(
                        request=chunk.request,
                        state=state,
                        latency_ms=int((monotonic() - chunk.started) * 1000),
                        audio_path=str(chunk.audio_path),
                        provider=event.provider or chunk.provider_name,
                        sample_rate_hz=event.sample_rate_hz or chunk.sample_rate_hz,
                        chunk_sequence=chunk.sequence,
                    )
                    chunk.playing_published = True
                continue

            if event.kind == "end":
                chunk.finished = True
                self._publish_playback_state(
                    request=chunk.request,
                    state="chunk_synthesis_completed",
                    latency_ms=int((monotonic() - chunk.started) * 1000),
                    audio_path=str(chunk.audio_path),
                    provider=event.provider or chunk.provider_name,
                    sample_rate_hz=event.sample_rate_hz or chunk.sample_rate_hz,
                    chunk_sequence=chunk.sequence,
                )
                self._publish_playback_state(
                    request=chunk.request,
                    state="chunk_completed",
                    latency_ms=int((monotonic() - chunk.started) * 1000),
                    audio_path=str(chunk.audio_path),
                    provider=event.provider or chunk.provider_name,
                    sample_rate_hz=event.sample_rate_hz or chunk.sample_rate_hz,
                    chunk_sequence=chunk.sequence,
                )
                return

            if event.kind == "error":
                raise RuntimeError(event.error or "streaming TTS synthesis failed")

    def _finish_streaming_session(self, session: _StreamingTtsSession) -> None:
        request = session.final_request or self._first_chunk_request(session)
        if request is None:
            return
        started = session.final_started or monotonic()
        return_code = self._close_continuous_playback(
            session.session_id,
            timeout_s=max(10, min(120, len(request.text) * 2 if request.text else 30)),
        )
        if return_code != 0:
            if self._playback_interrupted.is_set():
                raise RuntimeError("playback interrupted")
            raise RuntimeError(f"aplay exited with code {return_code}")
        self._publish_playback_state(
            request=request,
            state="completed",
            latency_ms=int((monotonic() - started) * 1000),
        )

    def _first_chunk_request(self, session: _StreamingTtsSession) -> TtsRequestEnvelope | None:
        with session.condition:
            if not session.chunks:
                return session.final_request
            first_key = min(session.chunks)
            return session.chunks[first_key].request

    def _first_streaming_session_id(self) -> str | None:
        with self._streaming_sessions_lock:
            return next(iter(self._streaming_sessions), None)

    def _discard_streaming_session(self, session_id: str) -> None:
        with self._streaming_sessions_lock:
            session = self._streaming_sessions.pop(session_id, None)
        if session is None:
            return
        with session.condition:
            session.stopped = True
            for chunk in session.chunks.values():
                chunk.events.put(_StreamingAudioEvent(kind="error", error="playback discarded"))
            session.condition.notify_all()
        if session.playback_thread is not None:
            session.playback_thread.join(timeout=0.2)

    def _stop_streaming_sessions(self, *, timeout_s: float) -> None:
        with self._streaming_sessions_lock:
            sessions = list(self._streaming_sessions.values())
            self._streaming_sessions.clear()
        for session in sessions:
            with session.condition:
                session.stopped = True
                for chunk in session.chunks.values():
                    chunk.events.put(_StreamingAudioEvent(kind="error", error="playback stopped"))
                session.condition.notify_all()
            if session.playback_thread is not None:
                session.playback_thread.join(timeout=timeout_s)

    def _stream_tts_chunk_to_continuous_playback(
        self,
        *,
        request: TtsRequestEnvelope,
        audio_path: Path,
        started: float,
    ) -> None:
        sample_rate_hz: int | None = None
        synthesized_published = False
        playing_published = request.session_id in self._continuous_playbacks

        with audio_path.open("wb") as raw_audio_file:
            for provider_name, event in self._stream_synthesize_with_fallback(
                request.text,
                voice=request.voice,
            ):
                if request.session_id in self._discarded_sessions:
                    raise RuntimeError("playback discarded")
                if event.kind == "start":
                    sample_rate_hz = event.sample_rate_hz or 22050
                    if not synthesized_published:
                        self._publish_playback_state(
                            request=request,
                            state="tts_task_started",
                            latency_ms=int((monotonic() - started) * 1000),
                            audio_path=str(audio_path),
                            provider=provider_name,
                            sample_rate_hz=sample_rate_hz,
                        )
                        synthesized_published = True
                    continue

                if event.kind == "audio":
                    if sample_rate_hz is None:
                        sample_rate_hz = 22050
                    playback_process = self._get_or_start_continuous_playback(
                        request=request,
                        sample_rate_hz=sample_rate_hz,
                    )
                    raw_audio_file.write(event.audio)
                    raw_audio_file.flush()
                    if playback_process.stdin is None:
                        raise RuntimeError("aplay stdin unavailable")
                    playback = self._continuous_playbacks[request.session_id]
                    playback.audio_queue.put(event.audio)
                    if not playing_published:
                        self._publish_playback_state(
                            request=request,
                            state="playing",
                            latency_ms=int((monotonic() - started) * 1000),
                            audio_path=str(audio_path),
                        )
                        playing_published = True
                    continue

                if event.kind == "end":
                    break

    def _get_or_start_continuous_playback(
        self,
        *,
        request: TtsRequestEnvelope,
        sample_rate_hz: int,
    ) -> subprocess.Popen[bytes]:
        playback = self._continuous_playbacks.get(request.session_id)
        if playback is not None:
            if playback.sample_rate_hz != sample_rate_hz:
                raise RuntimeError(
                    "continuous playback sample rate changed "
                    f"{playback.sample_rate_hz}->{sample_rate_hz}"
                )
            return playback.process

        process = subprocess.Popen(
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
        playback = _ContinuousPlayback(
            process=process,
            sample_rate_hz=sample_rate_hz,
            audio_queue=Queue(),
        )
        playback.writer_thread = Thread(
            target=self._continuous_playback_writer,
            name=f"tts-playback-writer-{request.session_id[:8]}",
            args=(playback,),
            daemon=True,
        )
        self._continuous_playbacks[request.session_id] = playback
        self._continuous_session_id = request.session_id
        with self._playback_lock:
            self._playback_process = process
            self._playback_interrupted.clear()
        playback.writer_thread.start()
        return process

    def _continuous_playback_writer(self, playback: _ContinuousPlayback) -> None:
        process = playback.process
        try:
            while True:
                audio = playback.audio_queue.get()
                if audio is None:
                    break
                if process.stdin is None:
                    raise RuntimeError("aplay stdin unavailable")
                process.stdin.write(audio)
                process.stdin.flush()
            if process.stdin is not None:
                process.stdin.close()
            playback.return_code = process.wait(timeout=120)
        except Exception as exc:
            playback.error = exc

    def _finalize_continuous_playback(
        self,
        *,
        request: TtsRequestEnvelope,
        started: float,
    ) -> None:
        return_code = self._close_continuous_playback(
            request.session_id,
            timeout_s=max(10, min(120, len(request.text) * 2 if request.text else 30)),
        )
        if return_code != 0:
            if self._playback_interrupted.is_set():
                raise RuntimeError("playback interrupted")
            raise RuntimeError(f"aplay exited with code {return_code}")
        self._publish_playback_state(
            request=request,
            state="completed",
            latency_ms=int((monotonic() - started) * 1000),
        )

    def _close_continuous_playback(self, session_id: str, *, timeout_s: float) -> int:
        playback = self._continuous_playbacks.pop(session_id, None)
        if self._continuous_session_id == session_id:
            self._continuous_session_id = None
        if playback is None:
            return 0
        process = playback.process
        playback.audio_queue.put(None)
        if playback.writer_thread is not None:
            playback.writer_thread.join(timeout=timeout_s)
            if playback.writer_thread.is_alive():
                self._interrupt_playback_process()
                raise RuntimeError("playback timed out")
        if playback.error is not None:
            raise RuntimeError(str(playback.error)) from playback.error
        return_code = playback.return_code
        if return_code is None:
            try:
                return_code = process.wait(timeout=1.0)
            except subprocess.TimeoutExpired as exc:
                self._interrupt_playback_process()
                raise RuntimeError("playback timed out") from exc
        try:
            return return_code
        finally:
            with self._playback_lock:
                if self._playback_process is process:
                    self._playback_process = None

    def _discard_continuous_playback(self, session_id: str) -> None:
        playback = self._continuous_playbacks.pop(session_id, None)
        if playback is None:
            return
        playback.audio_queue.put(None)
        if self._continuous_session_id == session_id:
            self._continuous_session_id = None
        if playback.writer_thread is not None:
            playback.writer_thread.join(timeout=0.2)
        with self._playback_lock:
            if self._playback_process is playback.process:
                self._playback_process = None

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
            for provider_name, event in self._stream_synthesize_with_fallback(
                request.text,
                voice=request.voice,
            ):
                if request.session_id in self._discarded_sessions:
                    raise RuntimeError("playback discarded")
                if event.kind == "start":
                    sample_rate_hz = event.sample_rate_hz or 22050
                    if not synthesized_published:
                        self._publish_playback_state(
                            request=request,
                            state="tts_task_started",
                            latency_ms=int((monotonic() - started) * 1000),
                            audio_path=str(audio_path),
                            provider=provider_name,
                            sample_rate_hz=sample_rate_hz,
                        )
                        synthesized_published = True
                    continue

                if event.kind == "audio":
                    if sample_rate_hz is None:
                        sample_rate_hz = 22050
                    if playback_process is None:
                        self._publish_playback_state(
                            request=request,
                            state="tts_first_audio",
                            latency_ms=int((monotonic() - started) * 1000),
                            audio_path=str(audio_path),
                            provider=provider_name,
                            sample_rate_hz=sample_rate_hz,
                        )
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
                            provider=provider_name,
                            sample_rate_hz=sample_rate_hz,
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

    def _play_raw_audio_file(
        self,
        *,
        request: TtsRequestEnvelope,
        audio_path: Path,
        started: float,
        sample_rate_hz: int,
    ) -> None:
        self._publish_playback_state(
            request=request,
            state="playing",
            latency_ms=int((monotonic() - started) * 1000),
            audio_path=str(audio_path),
            sample_rate_hz=sample_rate_hz,
        )
        process = subprocess.Popen(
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
                str(audio_path),
            ],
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
        provider: str | None = None,
        sample_rate_hz: int | None = None,
        chunk_sequence: int | None = None,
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
                    provider=provider,
                    text_chars=len(request.text),
                    sample_rate_hz=sample_rate_hz,
                    chunk_sequence=chunk_sequence,
                    conversation_id=request.conversation_id,
                    turn_index=request.turn_index,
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
