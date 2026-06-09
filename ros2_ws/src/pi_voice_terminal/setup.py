from setuptools import find_packages, setup


package_name = "pi_voice_terminal"


setup(
    name=package_name,
    version="0.1.0",
    packages=find_packages(exclude=["tests"]),
    data_files=[
        ("share/ament_index/resource_index/packages", [f"resource/{package_name}"]),
        (f"share/{package_name}", ["package.xml"]),
        (f"share/{package_name}/launch", ["launch/assistant.launch.py"]),
    ],
    install_requires=[
        "click",
        "setuptools",
        "gpiozero",
        "httpx",
        "numpy",
        "opencc-python-reimplemented",
        "paho-mqtt",
        "pypinyin",
        "pyserial",
        "sentencepiece",
        "sherpa-onnx",
        "smbus2",
        "webrtcvad-wheels",
        "websockets",
    ],
    zip_safe=True,
    maintainer="linalk",
    maintainer_email="3270615962@qq.com",
    description="ROS2 control plane for the Raspberry Pi voice terminal.",
    license="MIT",
    tests_require=["pytest"],
    entry_points={
        "console_scripts": [
            "voice_terminal_node = pi_voice_terminal.nodes.voice_terminal_node:main",
            "audio_frontend_node = pi_voice_terminal.nodes.audio_frontend_node:main",
            "session_orchestrator_node = pi_voice_terminal.nodes.session_orchestrator_node:main",
            "llm_router_node = pi_voice_terminal.nodes.llm_router_node:main",
            "tool_hub_node = pi_voice_terminal.nodes.tool_hub_node:main",
            "expression_display_node = pi_voice_terminal.nodes.expression_display_node:main",
            "focus_sensor_node = pi_voice_terminal.nodes.focus_sensor_node:main",
            "focus_guardian_node = pi_voice_terminal.nodes.focus_guardian_node:main",
            "flowmate_sync_node = pi_voice_terminal.nodes.flowmate_sync_node:main",
            "vision_tracking_node = pi_voice_terminal.nodes.vision_tracking_node:main",
            "mqtt_bridge_node = pi_voice_terminal.nodes.mqtt_bridge_node:main",
            "serial_rpc_bridge_node = pi_voice_terminal.nodes.serial_rpc_bridge_node:main",
            "audio_io_node = pi_voice_terminal.nodes.audio_io_node:main",
            "wake_vad_node = pi_voice_terminal.nodes.wake_vad_node:main",
            "wake_word_node = pi_voice_terminal.nodes.wake_word_node:main",
            "session_manager_node = pi_voice_terminal.nodes.session_manager_node:main",
            "asr_bridge_node = pi_voice_terminal.nodes.asr_bridge_node:main",
            "openclaw_bridge_node = pi_voice_terminal.nodes.openclaw_bridge_node:main",
            "tts_bridge_node = pi_voice_terminal.nodes.tts_bridge_node:main",
            "action_executor_node = pi_voice_terminal.nodes.action_executor_node:main",
            "metrics_node = pi_voice_terminal.nodes.metrics_node:main",
        ],
    },
)
