from __future__ import annotations

import io
import json
import os
import socket
import subprocess
import wave
from pathlib import Path
from time import monotonic, sleep

import httpx
import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, Response, UploadFile, WebSocket, WebSocketDisconnect


WHISPER_PORT = int(os.environ.get("WHISPER_PORT", "8081"))
WHISPER_INTERNAL_PORT = int(os.environ.get("WHISPER_INTERNAL_PORT", "18081"))
WHISPER_MODEL = os.environ.get("WHISPER_MODEL", "/models/whisper/ggml-base.bin")
WHISPER_THREADS = os.environ.get("WHISPER_THREADS", "3")
WHISPER_LANGUAGE = os.environ.get("WHISPER_LANGUAGE", "zh")
WHISPER_SERVER_BIN = os.environ.get(
    "WHISPER_SERVER_BIN",
    "/opt/whisper.cpp/build/bin/whisper-server",
)
WHISPER_STREAM_MIN_AUDIO_MS = max(160, int(os.environ.get("WHISPER_STREAM_MIN_AUDIO_MS", "640")))
WHISPER_STREAM_INFER_INTERVAL_MS = max(
    160,
    int(os.environ.get("WHISPER_STREAM_INFER_INTERVAL_MS", "720")),
)

app = FastAPI(title="pi-voice-terminal whisper wrapper")

_http_client: httpx.AsyncClient | None = None
_whisper_process: subprocess.Popen[bytes] | None = None


def _build_wav_bytes(pcm_bytes: bytes, *, sample_rate_hz: int, channels: int) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        wav_file.setnchannels(channels)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate_hz)
        wav_file.writeframes(pcm_bytes)
    return buffer.getvalue()


def _extract_text_from_payload(payload: object) -> tuple[str, str | None]:
    if isinstance(payload, dict):
        language = payload.get("language") if isinstance(payload.get("language"), str) else None
        if isinstance(payload.get("text"), str):
            return payload["text"].strip(), language
        if isinstance(payload.get("result"), str):
            return payload["result"].strip(), language
        segments = payload.get("segments")
        if isinstance(segments, list):
            text = " ".join(
                str(segment.get("text", "")).strip()
                for segment in segments
                if isinstance(segment, dict)
            ).strip()
            return text, language
        return json.dumps(payload, ensure_ascii=False), language
    return str(payload).strip(), None


def _wait_for_port(host: str, port: int, timeout_s: float = 45.0) -> None:
    deadline = monotonic() + timeout_s
    last_error: Exception | None = None
    while monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=0.5):
                sleep(0.5)
                return
        except OSError as exc:
            last_error = exc
            sleep(0.25)
    raise TimeoutError(f"whisper-server did not start on {host}:{port}") from last_error


def _start_internal_server() -> subprocess.Popen[bytes]:
    model_path = Path(WHISPER_MODEL).expanduser()
    if not model_path.exists():
        raise FileNotFoundError(f"Whisper model not found: {model_path}")

    command = [
        WHISPER_SERVER_BIN,
        "--host",
        "127.0.0.1",
        "--port",
        str(WHISPER_INTERNAL_PORT),
        "--model",
        str(model_path),
        "--threads",
        str(WHISPER_THREADS),
        "--language",
        WHISPER_LANGUAGE,
        "--no-timestamps",
        "--suppress-nst",
        "--best-of",
        "1",
        "--beam-size",
        "1",
        "--no-fallback",
    ]
    process = subprocess.Popen(command)
    try:
        _wait_for_port("127.0.0.1", WHISPER_INTERNAL_PORT)
    except Exception:
        process.terminate()
        try:
            process.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=1.0)
        raise
    return process


async def _proxy_inference_request(
    *,
    file_name: str,
    content: bytes,
    language: str | None,
    response_format: str,
) -> httpx.Response:
    if _http_client is None:
        raise RuntimeError("whisper proxy client is not initialized")
    return await _http_client.post(
        "/inference",
        data={
            "response_format": response_format,
            **({"language": language} if language and language != "auto" else {}),
        },
        files={"file": (file_name, content, "audio/wav")},
    )


async def _transcribe_pcm_buffer(
    pcm_bytes: bytes,
    *,
    sample_rate_hz: int,
    channels: int,
    language: str | None,
) -> tuple[str, str | None]:
    wav_bytes = _build_wav_bytes(
        pcm_bytes,
        sample_rate_hz=sample_rate_hz,
        channels=channels,
    )
    response = await _proxy_inference_request(
        file_name="stream.wav",
        content=wav_bytes,
        language=language,
        response_format="json",
    )
    response.raise_for_status()
    if "application/json" in response.headers.get("content-type", ""):
        payload = response.json()
    else:
        payload = {"text": response.text}
    return _extract_text_from_payload(payload)


@app.on_event("startup")
async def _startup() -> None:
    global _http_client, _whisper_process
    _whisper_process = _start_internal_server()
    _http_client = httpx.AsyncClient(
        base_url=f"http://127.0.0.1:{WHISPER_INTERNAL_PORT}",
        timeout=httpx.Timeout(120.0, connect=5.0),
    )


@app.on_event("shutdown")
async def _shutdown() -> None:
    global _http_client, _whisper_process
    if _http_client is not None:
        await _http_client.aclose()
        _http_client = None
    if _whisper_process is not None:
        _whisper_process.terminate()
        try:
            _whisper_process.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            _whisper_process.kill()
            _whisper_process.wait(timeout=1.0)
        _whisper_process = None


@app.post("/inference")
async def inference(
    file: UploadFile = File(...),
    response_format: str = Form("json"),
    language: str | None = Form(default=None),
) -> Response:
    try:
        content = await file.read()
        response = await _proxy_inference_request(
            file_name=file.filename or "audio.wav",
            content=content,
            language=language,
            response_format=response_format,
        )
        return Response(
            content=response.content,
            media_type=response.headers.get("content-type", "application/octet-stream"),
            status_code=response.status_code,
        )
    except httpx.HTTPStatusError as exc:
        raise HTTPException(status_code=exc.response.status_code, detail=exc.response.text) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.websocket("/ws")
async def stream_transcribe(websocket: WebSocket) -> None:
    await websocket.accept()
    try:
        start_payload = json.loads(await websocket.receive_text())
        if not isinstance(start_payload, dict) or str(start_payload.get("type", "")).lower() != "start":
            raise ValueError("first frame must be a start JSON object")

        sample_rate_hz = max(8000, int(start_payload.get("sample_rate_hz", 16000)))
        channels = max(1, int(start_payload.get("channels", 1)))
        language = start_payload.get("language")
        normalized_language = language if isinstance(language, str) and language != "auto" else None
        emit_partials = bool(start_payload.get("emit_partials", False))

        min_audio_bytes = max(
            sample_rate_hz * channels * 2 * WHISPER_STREAM_MIN_AUDIO_MS // 1000,
            sample_rate_hz * channels * 2 // 2,
        )
        await websocket.send_json(
            {
                "type": "start",
                "sample_rate_hz": sample_rate_hz,
                "channels": channels,
                "language": normalized_language,
            }
        )

        buffer = bytearray()
        last_emitted_text = ""
        last_emitted_language = normalized_language
        last_inferred_len = 0
        last_inference_at = 0.0

        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                raise WebSocketDisconnect

            binary = message.get("bytes")
            if binary is not None:
                buffer.extend(binary)
                now = monotonic()
                if (
                    emit_partials
                    and (
                    len(buffer) >= min_audio_bytes
                    and len(buffer) - last_inferred_len >= min_audio_bytes
                    and now - last_inference_at >= (WHISPER_STREAM_INFER_INTERVAL_MS / 1000)
                    )
                ):
                    text, detected_language = await _transcribe_pcm_buffer(
                        bytes(buffer),
                        sample_rate_hz=sample_rate_hz,
                        channels=channels,
                        language=normalized_language,
                    )
                    last_inference_at = now
                    last_inferred_len = len(buffer)
                    if detected_language:
                        last_emitted_language = detected_language
                    if text and text != last_emitted_text:
                        last_emitted_text = text
                        await websocket.send_json(
                            {
                                "type": "partial",
                                "text": text,
                                "language": last_emitted_language,
                            }
                        )
                continue

            text_frame = message.get("text")
            if text_frame is None:
                continue
            control = json.loads(text_frame)
            if not isinstance(control, dict):
                continue
            if str(control.get("type", "")).lower() != "end":
                continue

            final_text = last_emitted_text
            final_language = last_emitted_language
            needs_final_inference = bool(buffer) and (
                last_inferred_len < len(buffer) or (last_inferred_len == 0 and not last_emitted_text)
            )
            if needs_final_inference:
                final_text, detected_language = await _transcribe_pcm_buffer(
                    bytes(buffer),
                    sample_rate_hz=sample_rate_hz,
                    channels=channels,
                    language=normalized_language,
                )
                if detected_language:
                    final_language = detected_language
            await websocket.send_json(
                {
                    "type": "final",
                    "text": final_text,
                    "language": final_language,
                }
            )
            await websocket.send_json({"type": "end"})
            return
    except WebSocketDisconnect:
        return
    except Exception as exc:
        await websocket.send_json({"type": "error", "message": str(exc)})


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=WHISPER_PORT)
