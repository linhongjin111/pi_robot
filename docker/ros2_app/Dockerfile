FROM ros:jazzy-ros-base

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
    alsa-utils \
    bash \
    build-essential \
    curl \
    git \
    i2c-tools \
    libasound2-dev \
    portaudio19-dev \
    python3-opencv \
    python3-gpiozero \
    python3-colcon-common-extensions \
    python3-pip \
    python3-rpi.gpio \
    python3-rosdep \
    python3-vcstool \
    ros-jazzy-rmw-cyclonedds-cpp \
    && rm -rf /var/lib/apt/lists/*

RUN PIP_DEFAULT_TIMEOUT=180 python3 -m pip install --retries 5 --no-cache-dir --break-system-packages \
    click \
    cryptography \
    gpiozero \
    httpx \
    numpy \
    opencc-python-reimplemented \
    pigpio \
    pypinyin \
    sentencepiece \
    sherpa-onnx \
    smbus2 \
    webrtcvad-wheels \
    websockets

RUN PIP_DEFAULT_TIMEOUT=300 python3 -m pip install --retries 10 --no-cache-dir --break-system-packages \
    --no-deps \
    --index-url https://pypi.tuna.tsinghua.edu.cn/simple \
    opencv-contrib-python-headless==4.12.0.88

RUN PIP_DEFAULT_TIMEOUT=300 python3 -m pip install --retries 10 --no-cache-dir --break-system-packages \
    --index-url https://pypi.tuna.tsinghua.edu.cn/simple \
    ai-edge-litert==2.1.5

WORKDIR /workspace
