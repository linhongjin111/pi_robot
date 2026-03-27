FROM python:3.13-slim-bookworm

ENV DEBIAN_FRONTEND=noninteractive
ENV PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    bash \
    ca-certificates \
    curl \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir \
    "piper-tts[http]" \
    fastapi \
    websockets \
    uvicorn

COPY docker/piper_local/piper_server.py /opt/piper_server.py

WORKDIR /models
