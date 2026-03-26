FROM debian:bookworm-slim

ENV DEBIAN_FRONTEND=noninteractive
ARG WHISPER_REPO_URL=https://gitee.com/mirrors/whisper.cpp.git

RUN apt-get update && apt-get install -y --no-install-recommends \
    bash \
    build-essential \
    ca-certificates \
    cmake \
    curl \
    git \
    libcurl4-openssl-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /opt

RUN git clone --depth 1 ${WHISPER_REPO_URL} whisper.cpp

WORKDIR /opt/whisper.cpp

RUN cmake -S . -B build && cmake --build build --config Release --target whisper-server -j2
