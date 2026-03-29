from __future__ import annotations

from dataclasses import dataclass
from typing import Any


def _empty_object_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {},
        "required": [],
        "additionalProperties": False,
    }


def _object_schema(
    *,
    properties: dict[str, Any],
    required: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": required or [],
        "additionalProperties": False,
    }


@dataclass(frozen=True)
class CapabilityDefinition:
    name: str
    description: str
    input_schema: dict[str, Any]
    execution_mode: str
    timeout_ms: int
    idempotent: bool
    permission_scope: str
    adapter: str
    board_constraints: tuple[str, ...]
    legacy_action_name: str | None = None
    mcp_name: str | None = None

    def to_function_tool(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.legacy_action_name or self.name,
                "description": self.description,
                "parameters": self.input_schema,
            },
        }

    def to_mcp_descriptor(self) -> dict[str, Any]:
        if not self.mcp_name:
            raise ValueError(f"Capability {self.name} does not expose an MCP descriptor")
        return {
            "name": self.mcp_name,
            "description": self.description,
            "inputSchema": self.input_schema,
        }


class CapabilityRegistry:
    def __init__(self, capabilities: list[CapabilityDefinition]) -> None:
        self._capabilities = tuple(capabilities)
        self._by_name = {capability.name: capability for capability in self._capabilities}
        self._by_legacy_action = {
            capability.legacy_action_name: capability
            for capability in self._capabilities
            if capability.legacy_action_name
        }
        self._by_mcp_name = {
            capability.mcp_name: capability
            for capability in self._capabilities
            if capability.mcp_name
        }

    def list_capabilities(self) -> list[CapabilityDefinition]:
        return list(self._capabilities)

    def get_by_name(self, name: str) -> CapabilityDefinition | None:
        return self._by_name.get(name)

    def get_by_legacy_action_name(self, name: str) -> CapabilityDefinition | None:
        return self._by_legacy_action.get(name)

    def get_by_mcp_name(self, name: str) -> CapabilityDefinition | None:
        return self._by_mcp_name.get(name)

    def list_mcp_capabilities(self) -> list[CapabilityDefinition]:
        return [capability for capability in self._capabilities if capability.mcp_name]

    def list_function_capabilities(self) -> list[CapabilityDefinition]:
        return [capability for capability in self._capabilities if capability.legacy_action_name]


def _build_default_capability_registry() -> CapabilityRegistry:
    return CapabilityRegistry(
        [
            CapabilityDefinition(
                name="query_status",
                description=(
                    "Provides the real-time information of the device, including speaker volume, "
                    "GPIO-backed peripherals, and process health."
                ),
                input_schema=_empty_object_schema(),
                execution_mode="local_sync",
                timeout_ms=500,
                idempotent=True,
                permission_scope="device.status.read",
                adapter="system",
                board_constraints=("rpi4_voice_hat",),
                legacy_action_name="query_status",
                mcp_name="self.get_device_status",
            ),
            CapabilityDefinition(
                name="set_volume",
                description="Set the playback volume of the on-device speaker.",
                input_schema=_object_schema(
                    properties={
                        "level": {
                            "type": "integer",
                            "minimum": 0,
                            "maximum": 100,
                            "description": "Target speaker volume percentage.",
                        }
                    },
                    required=["level"],
                ),
                execution_mode="local_sync",
                timeout_ms=1000,
                idempotent=True,
                permission_scope="device.audio.basic",
                adapter="system",
                board_constraints=("rpi4_voice_hat",),
                legacy_action_name="set_volume",
                mcp_name="self.audio_speaker.set_volume",
            ),
            CapabilityDefinition(
                name="set_led",
                description="Turn the RGB indicator LED on or off with a named color.",
                input_schema=_object_schema(
                    properties={
                        "on": {
                            "type": "boolean",
                            "description": "Whether the RGB LED should be active.",
                        },
                        "color": {
                            "type": "string",
                            "enum": ["red", "green", "blue"],
                            "description": "Named LED color when the light is on.",
                        },
                    },
                    required=["on"],
                ),
                execution_mode="local_sync",
                timeout_ms=800,
                idempotent=True,
                permission_scope="device.actuator.basic",
                adapter="gpio",
                board_constraints=("rpi4_voice_hat",),
                legacy_action_name="set_led",
                mcp_name="self.light.set_color",
            ),
            CapabilityDefinition(
                name="servo_wave",
                description="Perform a small servo wave motion using the configured local GPIO profile.",
                input_schema=_object_schema(
                    properties={
                        "count": {
                            "type": "integer",
                            "minimum": 1,
                            "maximum": 3,
                            "default": 1,
                            "description": "Number of wave cycles to perform.",
                        }
                    }
                ),
                execution_mode="local_sync",
                timeout_ms=1500,
                idempotent=False,
                permission_scope="device.actuator.extended",
                adapter="servo",
                board_constraints=("rpi4_voice_hat",),
                legacy_action_name="servo_wave",
                mcp_name="self.servo.wave",
            ),
        ]
    )


_DEFAULT_CAPABILITY_REGISTRY = _build_default_capability_registry()


def default_capability_registry() -> CapabilityRegistry:
    return _DEFAULT_CAPABILITY_REGISTRY

