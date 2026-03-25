from __future__ import annotations

import base64
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field


app = FastAPI(title="piper-local")


class SynthesizeRequest(BaseModel):
    text: str = Field(min_length=1)
    voice_model: str | None = None


class SynthesizeResponse(BaseModel):
    ok: bool
    audio_b64: str
    sample_rate_hz: int


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/synthesize", response_model=SynthesizeResponse)
def synthesize(request: SynthesizeRequest) -> SynthesizeResponse:
    model_path = request.voice_model or os.environ.get("PIPER_MODEL")
    if not model_path:
        raise HTTPException(status_code=500, detail="PIPER_MODEL is not configured")

    resolved = Path(model_path)
    if not resolved.exists():
        raise HTTPException(status_code=500, detail=f"Voice model not found: {resolved}")

    # Placeholder response until Piper CLI integration is wired in the next milestone.
    silence_wav = (
        b"RIFF$\x00\x00\x00WAVEfmt "
        b"\x10\x00\x00\x00\x01\x00\x01\x00\x80>\x00\x00\x00}\x00\x00"
        b"\x02\x00\x10\x00data\x00\x00\x00\x00"
    )
    return SynthesizeResponse(
        ok=True,
        audio_b64=base64.b64encode(silence_wav).decode("ascii"),
        sample_rate_hz=16000,
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PIPER_PORT", "5000")))
