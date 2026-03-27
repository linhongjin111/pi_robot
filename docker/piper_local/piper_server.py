from __future__ import annotations

import io
import json
import os
import threading
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import uvicorn
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import Response
from pydantic import BaseModel
from piper.voice import PiperVoice


PIPER_PORT = int(os.environ.get("PIPER_PORT", "5000"))
PIPER_DATA_DIR = Path(os.environ.get("PIPER_DATA_DIR", "/models/piper")).expanduser()
PIPER_DEFAULT_VOICE = os.environ.get("PIPER_VOICE", "zh_CN-huayan-medium").strip()

app = FastAPI(title="pi-voice-terminal piper wrapper")


@dataclass
class LoadedVoice:
    name: str
    model_path: Path
    config_path: Path
    voice: PiperVoice
    sample_rate_hz: int
    lock: threading.Lock


class SynthesisRequest(BaseModel):
    text: str
    voice: str | None = None


_cache_lock = threading.Lock()
_voice_cache: dict[str, LoadedVoice] = {}


def _candidate_model_paths(voice_name: str) -> list[Path]:
    if not voice_name:
        return []

    candidate = Path(voice_name).expanduser()
    if candidate.is_file():
        return [candidate]

    names = [voice_name]
    if not voice_name.endswith(".onnx"):
        names.append(f"{voice_name}.onnx")

    matches: list[Path] = []
    for name in names:
        direct = PIPER_DATA_DIR / name
        if direct.is_file():
            matches.append(direct)
        matches.extend(path for path in PIPER_DATA_DIR.rglob(name) if path.is_file())

    unique: list[Path] = []
    seen: set[str] = set()
    for path in matches:
        normalized = str(path.resolve())
        if normalized in seen:
            continue
        seen.add(normalized)
        unique.append(path)
    return unique


def _resolve_voice_files(voice_name: str | None) -> tuple[str, Path, Path]:
    resolved_name = (voice_name or PIPER_DEFAULT_VOICE).strip()
    for model_path in _candidate_model_paths(resolved_name):
        config_path = Path(f"{model_path}.json")
        if config_path.is_file():
            return resolved_name, model_path, config_path
    raise FileNotFoundError(f"Unable to resolve Piper voice {resolved_name!r} in {PIPER_DATA_DIR}")


def _coerce_pcm_chunk(chunk: object) -> bytes:
    audio_int16_bytes = getattr(chunk, "audio_int16_bytes", None)
    if isinstance(audio_int16_bytes, bytes):
        return audio_int16_bytes
    if isinstance(audio_int16_bytes, bytearray):
        return bytes(audio_int16_bytes)
    if isinstance(audio_int16_bytes, memoryview):
        return audio_int16_bytes.tobytes()
    if isinstance(chunk, bytes):
        return chunk
    if isinstance(chunk, bytearray):
        return bytes(chunk)
    if isinstance(chunk, memoryview):
        return chunk.tobytes()
    if isinstance(chunk, list):
        return bytes(chunk)
    raise TypeError(f"Unsupported audio chunk type: {type(chunk)!r}")


def _get_voice(voice_name: str | None) -> LoadedVoice:
    resolved_name, model_path, config_path = _resolve_voice_files(voice_name)
    with _cache_lock:
        cached = _voice_cache.get(resolved_name)
        if cached is not None:
            return cached
        voice = PiperVoice.load(str(model_path), config_path=str(config_path))
        loaded = LoadedVoice(
            name=resolved_name,
            model_path=model_path,
            config_path=config_path,
            voice=voice,
            sample_rate_hz=int(voice.config.sample_rate),
            lock=threading.Lock(),
        )
        _voice_cache[resolved_name] = loaded
        return loaded


def _iterate_pcm(loaded_voice: LoadedVoice, text: str) -> Iterable[bytes]:
    with loaded_voice.lock:
        if hasattr(loaded_voice.voice, "synthesize_stream_raw"):
            chunks = loaded_voice.voice.synthesize_stream_raw(text)
        else:
            chunks = loaded_voice.voice.synthesize(text)
        for chunk in chunks:
            pcm_chunk = _coerce_pcm_chunk(chunk)
            if pcm_chunk:
                yield pcm_chunk


def _build_wav_bytes(loaded_voice: LoadedVoice, text: str) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(loaded_voice.sample_rate_hz)
        for chunk in _iterate_pcm(loaded_voice, text):
            wav_file.writeframes(chunk)
    return buffer.getvalue()


@app.on_event("startup")
def _warm_default_voice() -> None:
    _get_voice(None)


@app.post("/")
def synthesize(request: SynthesisRequest) -> Response:
    text = request.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="text must not be empty")
    try:
        loaded_voice = _get_voice(request.voice)
        audio = _build_wav_bytes(loaded_voice, text)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return Response(content=audio, media_type="audio/wav")


@app.websocket("/ws")
async def stream_synthesize(websocket: WebSocket) -> None:
    await websocket.accept()
    try:
        payload = json.loads(await websocket.receive_text())
        if not isinstance(payload, dict):
            raise ValueError("request payload must be a JSON object")
        text = str(payload.get("text", "")).strip()
        voice_name = payload.get("voice")
        if not text:
            raise ValueError("text must not be empty")

        loaded_voice = _get_voice(voice_name if isinstance(voice_name, str) else None)
        await websocket.send_json(
            {
                "type": "start",
                "sample_rate_hz": loaded_voice.sample_rate_hz,
                "voice": loaded_voice.name,
            }
        )
        for chunk in _iterate_pcm(loaded_voice, text):
            await websocket.send_bytes(chunk)
        await websocket.send_json({"type": "end"})
    except WebSocketDisconnect:
        return
    except Exception as exc:
        await websocket.send_json({"type": "error", "message": str(exc)})


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=PIPER_PORT)
