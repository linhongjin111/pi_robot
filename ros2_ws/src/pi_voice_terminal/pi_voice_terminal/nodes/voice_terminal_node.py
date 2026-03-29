from __future__ import annotations

from importlib import import_module
from typing import Callable

from ._ros import rclpy, require_rclpy
from ..runtime_topology import RuntimeNodeSpec, default_runtime_node_specs


RuntimeNodeFactory = Callable[[RuntimeNodeSpec], object]


def instantiate_runtime_node(spec: RuntimeNodeSpec) -> object:
    module = import_module(spec.module)
    try:
        node_class = getattr(module, spec.class_name)
    except AttributeError as exc:
        raise RuntimeError(
            f"runtime node {spec.node_name} is missing class {spec.class_name} in {spec.module}"
        ) from exc
    return node_class()


def build_runtime_nodes(factory: RuntimeNodeFactory | None = None) -> list[object]:
    create = factory or instantiate_runtime_node
    return [create(spec) for spec in default_runtime_node_specs()]


def destroy_runtime_nodes(nodes: list[object]) -> None:
    for node in reversed(nodes):
        destroy = getattr(node, "destroy_node", None)
        if callable(destroy):
            destroy()


def main(args: list[str] | None = None) -> None:
    require_rclpy()
    from rclpy.executors import MultiThreadedExecutor

    rclpy.init(args=args)
    executor = MultiThreadedExecutor()
    nodes: list[object] = []
    try:
        nodes = build_runtime_nodes()
        for node in nodes:
            executor.add_node(node)
        executor.spin()
    finally:
        for node in nodes:
            try:
                executor.remove_node(node)
            except Exception:
                continue
        destroy_runtime_nodes(nodes)
        rclpy.shutdown()
