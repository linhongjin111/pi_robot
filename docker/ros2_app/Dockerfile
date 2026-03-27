FROM ros:jazzy-ros-base

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
    alsa-utils \
    bash \
    build-essential \
    curl \
    git \
    libasound2-dev \
    portaudio19-dev \
    python3-gpiozero \
    python3-colcon-common-extensions \
    python3-pip \
    python3-rpi.gpio \
    python3-rosdep \
    python3-vcstool \
    ros-jazzy-rmw-cyclonedds-cpp \
    && rm -rf /var/lib/apt/lists/*

RUN python3 -m pip install --no-cache-dir --break-system-packages \
    cryptography \
    gpiozero \
    httpx \
    numpy \
    webrtcvad-wheels \
    websockets

WORKDIR /workspace
