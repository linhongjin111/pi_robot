from __future__ import annotations

import json
from time import monotonic
from typing import Any

from ..boards.base import BoardProfile, CapabilityBinding
from .capability_registry import CapabilityDefinition, CapabilityRegistry, default_capability_registry
from .contracts import SkillAction, SkillReceipt, normalize_led_color


class ToolHub:
    def __init__(
        self,
        *,
        registry: CapabilityRegistry | None = None,
        board_profile: BoardProfile,
        adapters: dict[str, object],
    ) -> None:
        self._registry = registry or default_capability_registry()
        self._board_profile = board_profile
        self._adapters = dict(adapters)

    @property
    def registry(self) -> CapabilityRegistry:
        return self._registry

    @property
    def board_profile(self) -> BoardProfile:
        return self._board_profile

    def list_capabilities(self) -> list[CapabilityDefinition]:
        return self._registry.list_capabilities()

    def list_mcp_tools(self) -> list[dict[str, Any]]:
        return [capability.to_mcp_descriptor() for capability in self._registry.list_mcp_capabilities()]

    def list_function_tools(self) -> list[dict[str, Any]]:
        return [capability.to_function_tool() for capability in self._registry.list_function_capabilities()]

    def get_device_status_payload(self) -> dict[str, Any]:
        receipt = self.execute_skill_action(SkillAction(name="query_status", arguments={}))
        try:
            payload = json.loads(receipt.message)
        except json.JSONDecodeError:
            return {"raw": receipt.message}
        return payload if isinstance(payload, dict) else {"raw": receipt.message}

    def execute_skill_action(self, action: SkillAction) -> SkillReceipt:
        action.validate()
        capability = self._registry.get_by_legacy_action_name(action.name)
        if capability is None:
            raise ValueError(f"Unsupported capability action: {action.name}")
        return self.execute_capability(capability.name, action.arguments)

    def execute_capability(self, capability_name: str, arguments: dict[str, Any]) -> SkillReceipt:
        capability = self._registry.get_by_name(capability_name)
        if capability is None:
            raise ValueError(f"Unknown capability: {capability_name}")

        binding = self._board_profile.resolve_capability(capability_name)
        started = monotonic()
        message = self._dispatch(capability=capability, binding=binding, arguments=arguments)
        return SkillReceipt(
            ok=True,
            name=capability.legacy_action_name or capability.name,
            latency_ms=max(1, int((monotonic() - started) * 1000)),
            message=message,
        )

    def close(self) -> None:
        for adapter in self._adapters.values():
            close = getattr(adapter, "close", None)
            if callable(close):
                close()

    def _dispatch(
        self,
        *,
        capability: CapabilityDefinition,
        binding: CapabilityBinding,
        arguments: dict[str, Any],
    ) -> str:
        adapter = self._adapters.get(binding.adapter_name)
        if adapter is None:
            raise RuntimeError(
                f"Adapter {binding.adapter_name} is not registered for {capability.name}"
            )

        if capability.name == "query_status":
            return adapter.query_status_text()

        if capability.name == "set_volume":
            return adapter.set_volume(int(arguments["level"]))

        if capability.name == "set_led":
            on = bool(arguments["on"])
            default_color = str(binding.config.get("default_color", "red"))
            color = normalize_led_color(arguments.get("color")) or default_color
            if on:
                adapter.set_color(color)
                return (
                    f"rgb led {color} on via "
                    f"GPIO{binding.config.get('red_pin')}/"
                    f"GPIO{binding.config.get('green_pin')}/"
                    f"GPIO{binding.config.get('blue_pin')}"
                )

            adapter.off()
            return (
                "rgb led off via "
                f"GPIO{binding.config.get('red_pin')}/"
                f"GPIO{binding.config.get('green_pin')}/"
                f"GPIO{binding.config.get('blue_pin')}"
            )

        if capability.name == "servo_wave":
            return adapter.wave(int(arguments.get("count", 1)))

        raise ValueError(f"Unsupported capability dispatch: {capability.name}")
