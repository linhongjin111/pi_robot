from launch import LaunchDescription
from launch_ros.actions import Node
from pi_voice_terminal.runtime_topology import default_runtime_node_specs


def generate_launch_description() -> LaunchDescription:
    return LaunchDescription(
        [
            Node(
                package="pi_voice_terminal",
                executable=spec.executable,
                name=spec.node_name,
                output="screen",
            )
            for spec in default_runtime_node_specs()
        ]
    )
