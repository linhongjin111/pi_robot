from launch import LaunchDescription
from launch_ros.actions import Node


def generate_launch_description() -> LaunchDescription:
    return LaunchDescription(
        [
            Node(package="pi_voice_terminal", executable="audio_io_node", output="screen"),
            Node(package="pi_voice_terminal", executable="wake_vad_node", output="screen"),
            Node(package="pi_voice_terminal", executable="wake_word_node", output="screen"),
            Node(package="pi_voice_terminal", executable="session_manager_node", output="screen"),
            Node(package="pi_voice_terminal", executable="asr_bridge_node", output="screen"),
            Node(package="pi_voice_terminal", executable="openclaw_bridge_node", output="screen"),
            Node(package="pi_voice_terminal", executable="tts_bridge_node", output="screen"),
            Node(package="pi_voice_terminal", executable="action_executor_node", output="screen"),
            Node(package="pi_voice_terminal", executable="metrics_node", output="screen"),
        ]
    )
