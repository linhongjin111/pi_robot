FROM python:3.13-slim-bookworm

ENV DEBIAN_FRONTEND=noninteractive
ARG WHISPER_REPO_URL=https://gitee.com/mirrors/whisper.cpp.git

RUN apt-get update && apt-get install -y --no-install-recommends \
    bash \
    build-essential \
    ca-certificates \
    cmake \
    curl \
    git \
    libgomp1 \
    libcurl4-openssl-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /opt

RUN git clone --depth 1 ${WHISPER_REPO_URL} whisper.cpp

WORKDIR /opt/whisper.cpp

RUN cmake -S . -B build && cmake --build build --config Release --target whisper-server -j2

RUN pip install --no-cache-dir \
    fastapi \
    httpx \
    python-multipart \
    websockets \
    uvicorn

COPY docker/whisper_local/whisper_server.py /opt/whisper_server.py
