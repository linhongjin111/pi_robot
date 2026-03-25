FROM node:24-bookworm-slim

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
    bash \
    ca-certificates \
    curl \
    git \
    && rm -rf /var/lib/apt/lists/*

RUN npm install -g openclaw@latest

COPY docker/openclaw_gateway/bootstrap.sh /usr/local/bin/openclaw-bootstrap.sh
RUN chmod +x /usr/local/bin/openclaw-bootstrap.sh

WORKDIR /workspace
