from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, Callable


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


def _normalize_led_arguments(arguments: dict[str, Any]) -> dict[str, Any]:
    from .contracts import normalize_led_color

    normalized = dict(arguments)
    color = normalized.get("color")
    if color is not None:
        canonical = normalize_led_color(color)
        if canonical is not None:
            normalized["color"] = canonical
    return normalized


def _normalize_face_expression_arguments(arguments: dict[str, Any]) -> dict[str, Any]:
    from .face_expression import normalize_custom_face_spec, normalize_face_expression

    normalized = dict(arguments)
    face_fields = {"eyes", "mouth", "eyebrows", "cheeks", "decoration", "animation"}
    face = normalized.get("face") if isinstance(normalized.get("face"), dict) else {}
    face = dict(face)
    for field_name in face_fields:
        if field_name in normalized:
            face[field_name] = normalized.pop(field_name)

    mode = normalized.get("mode")
    if isinstance(mode, str):
        normalized["mode"] = mode.strip().lower()

    expression = normalized.get("expression")
    canonical = normalize_face_expression(expression)
    if canonical is not None:
        normalized["expression"] = canonical

    if face:
        custom = normalize_custom_face_spec(face)
        normalized["face"] = custom.to_dict() if custom is not None else face
        normalized.setdefault("mode", "custom")

    if normalized.get("mode", "preset") == "preset" and "expression" not in normalized:
        raise CapabilityValidationError("set_face_expression.arguments.expression is required for preset mode")
    if normalized.get("mode") == "custom" and "face" not in normalized:
        raise CapabilityValidationError("set_face_expression.arguments.face is required for custom mode")
    return normalized


class CapabilityValidationError(ValueError):
    pass


def _json_type_matches(expected_type: str, value: Any) -> bool:
    if expected_type == "object":
        return isinstance(value, dict)
    if expected_type == "array":
        return isinstance(value, list)
    if expected_type == "string":
        return isinstance(value, str)
    if expected_type == "boolean":
        return isinstance(value, bool)
    if expected_type == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected_type == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return True


def _validate_against_schema(value: Any, schema: dict[str, Any], *, path: str) -> Any:
    expected_type = str(schema.get("type", "")).strip()
    if expected_type:
        if not _json_type_matches(expected_type, value):
            raise CapabilityValidationError(f"{path} must be {expected_type}")

    if expected_type == "object":
        properties = schema.get("properties", {})
        if not isinstance(properties, dict):
            properties = {}
        required = schema.get("required", [])
        if not isinstance(required, list):
            required = []

        normalized_object: dict[str, Any] = {}
        if schema.get("additionalProperties", True) is False:
            unknown = sorted(key for key in value if key not in properties)
            if unknown:
                raise CapabilityValidationError(
                    f"{path} contains unsupported field(s): {', '.join(unknown)}"
                )

        for key, property_schema in properties.items():
            if key in value:
                if not isinstance(property_schema, dict):
                    property_schema = {}
                normalized_object[key] = _validate_against_schema(
                    value[key],
                    property_schema,
                    path=f"{path}.{key}",
                )
                continue
            if "default" in property_schema:
                normalized_object[key] = deepcopy(property_schema["default"])

        missing = [key for key in required if key not in normalized_object]
        if missing:
            raise CapabilityValidationError(
                f"{path} is missing required field(s): {', '.join(missing)}"
            )
        return normalized_object

    if expected_type == "array":
        item_schema = schema.get("items", {})
        if not isinstance(item_schema, dict):
            item_schema = {}
        return [
            _validate_against_schema(item, item_schema, path=f"{path}[{index}]")
            for index, item in enumerate(value)
        ]

    if "enum" in schema:
        enum_values = schema.get("enum")
        if isinstance(enum_values, list) and value not in enum_values:
            allowed = ", ".join(str(item) for item in enum_values)
            raise CapabilityValidationError(f"{path} must be one of: {allowed}")

    if expected_type in {"integer", "number"}:
        minimum = schema.get("minimum")
        if isinstance(minimum, (int, float)) and value < minimum:
            raise CapabilityValidationError(f"{path} must be >= {minimum}")
        maximum = schema.get("maximum")
        if isinstance(maximum, (int, float)) and value > maximum:
            raise CapabilityValidationError(f"{path} must be <= {maximum}")

    return value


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
    argument_aliases: dict[str, str] = field(default_factory=dict)
    arguments_normalizer: Callable[[dict[str, Any]], dict[str, Any]] | None = None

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

    def normalize_arguments(self, arguments: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(arguments, dict):
            raise CapabilityValidationError(f"{self.name}.arguments must be object")

        canonical_arguments: dict[str, Any] = {}
        for key, value in arguments.items():
            alias_target = self.argument_aliases.get(key, key)
            if alias_target in canonical_arguments and canonical_arguments[alias_target] != value:
                raise CapabilityValidationError(
                    f"{self.name}.arguments.{alias_target} was provided multiple times"
                )
            canonical_arguments[alias_target] = value

        if self.arguments_normalizer is not None:
            canonical_arguments = self.arguments_normalizer(canonical_arguments)

        validated = _validate_against_schema(
            canonical_arguments,
            self.input_schema,
            path=f"{self.name}.arguments",
        )
        if not isinstance(validated, dict):
            raise CapabilityValidationError(f"{self.name}.arguments must be object")
        return validated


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

    def list_function_tools(self) -> list[dict[str, Any]]:
        return [capability.to_function_tool() for capability in self.list_function_capabilities()]

    def normalize_capability_arguments(
        self, capability_name: str, arguments: dict[str, Any]
    ) -> tuple[CapabilityDefinition, dict[str, Any]]:
        capability = self.get_by_name(capability_name)
        if capability is None:
            raise CapabilityValidationError(f"Unknown capability: {capability_name}")
        return capability, capability.normalize_arguments(arguments)

    def normalize_legacy_action_arguments(
        self, action_name: str, arguments: dict[str, Any]
    ) -> tuple[CapabilityDefinition, dict[str, Any]]:
        capability = self.get_by_legacy_action_name(action_name)
        if capability is None:
            raise CapabilityValidationError(f"Unsupported skill: {action_name}")
        return capability, capability.normalize_arguments(arguments)

    def normalize_mcp_arguments(
        self, mcp_name: str, arguments: dict[str, Any]
    ) -> tuple[CapabilityDefinition, dict[str, Any]]:
        capability = self.get_by_mcp_name(mcp_name)
        if capability is None:
            raise CapabilityValidationError(f"Unknown MCP tool: {mcp_name}")
        return capability, capability.normalize_arguments(arguments)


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
                argument_aliases={"volume": "level"},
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
                arguments_normalizer=_normalize_led_arguments,
            ),
            CapabilityDefinition(
                name="set_face_expression",
                description=(
                    "Set the robot face expression on the front I2C OLED display for a short "
                    "duration. Use preset mode for semantic emotions, or custom mode to compose "
                    "a safe OLED face from eyes, mouth, eyebrows, cheeks, decoration, and animation."
                ),
                input_schema=_object_schema(
                    properties={
                        "mode": {
                            "type": "string",
                            "enum": ["preset", "custom"],
                            "description": "Use preset for named expressions or custom for a composable OLED face.",
                        },
                        "expression": {
                            "type": "string",
                            "enum": [
                                "neutral",
                                "listening",
                                "thinking",
                                "speaking",
                                "happy",
                                "sad",
                                "surprised",
                                "error",
                            ],
                            "description": "Preset face expression to show on the OLED display.",
                        },
                        "face": {
                            "type": "object",
                            "properties": {
                                "eyes": {
                                    "type": "string",
                                    "enum": ["dot", "round", "sleepy", "wink", "heart", "sparkle", "angry"],
                                    "default": "round",
                                    "description": "Custom eye style.",
                                },
                                "mouth": {
                                    "type": "string",
                                    "enum": ["flat", "smile", "omega", "open", "sad", "surprised"],
                                    "default": "smile",
                                    "description": "Custom mouth style.",
                                },
                                "eyebrows": {
                                    "type": "string",
                                    "enum": ["none", "raised", "angry", "worried"],
                                    "default": "none",
                                    "description": "Custom eyebrow style.",
                                },
                                "cheeks": {
                                    "type": "boolean",
                                    "default": False,
                                    "description": "Whether to draw small cheeks.",
                                },
                                "decoration": {
                                    "type": "string",
                                    "enum": ["none", "tears", "sweat", "music_note"],
                                    "default": "none",
                                    "description": "Optional small face decoration.",
                                },
                                "animation": {
                                    "type": "string",
                                    "enum": ["none", "blink", "bounce", "talk", "pulse"],
                                    "default": "none",
                                    "description": "Safe OLED animation style.",
                                },
                            },
                            "required": [],
                            "additionalProperties": False,
                            "description": "Composable custom face spec for mode=custom.",
                        },
                        "duration_ms": {
                            "type": "integer",
                            "minimum": 200,
                            "maximum": 10000,
                            "default": 2000,
                            "description": "How long to keep the expression before automatic state control resumes.",
                        },
                    },
                ),
                execution_mode="local_sync",
                timeout_ms=500,
                idempotent=True,
                permission_scope="device.display.basic",
                adapter="face_display",
                board_constraints=("rpi4_voice_hat",),
                legacy_action_name="set_face_expression",
                mcp_name="self.face.set_expression",
                arguments_normalizer=_normalize_face_expression_arguments,
            ),
            CapabilityDefinition(
                name="servo_wave",
                description=(
                    "Perform a combined servo gesture: shake left/right and nod up/down. "
                    "Prefer servo_shake for left/right only and servo_nod for up/down only."
                ),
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
            CapabilityDefinition(
                name="servo_shake",
                description=(
                    "Shake the servo left and right like a head shake. Use this for 摇头, "
                    "or 左右摆动."
                ),
                input_schema=_object_schema(
                    properties={
                        "count": {
                            "type": "integer",
                            "minimum": 1,
                            "maximum": 3,
                            "default": 1,
                            "description": "Number of left-right shake cycles to perform.",
                        }
                    }
                ),
                execution_mode="local_sync",
                timeout_ms=1500,
                idempotent=False,
                permission_scope="device.actuator.extended",
                adapter="servo",
                board_constraints=("rpi4_voice_hat",),
                legacy_action_name="servo_shake",
                mcp_name="self.servo.shake",
            ),
            CapabilityDefinition(
                name="servo_nod",
                description=(
                    "Nod the servo up and down like a head nod. Use this for 点头, 上下摆动, "
                    "or explicit nodding requests."
                ),
                input_schema=_object_schema(
                    properties={
                        "count": {
                            "type": "integer",
                            "minimum": 1,
                            "maximum": 3,
                            "default": 1,
                            "description": "Number of up-down nod cycles to perform.",
                        }
                    }
                ),
                execution_mode="local_sync",
                timeout_ms=1500,
                idempotent=False,
                permission_scope="device.actuator.extended",
                adapter="servo",
                board_constraints=("rpi4_voice_hat",),
                legacy_action_name="servo_nod",
                mcp_name="self.servo.nod",
            ),
            CapabilityDefinition(
                name="start_tracking",
                description=(
                    "Start camera-based face/person tracking so the pan-tilt camera keeps looking "
                    "at the user. Use this for 看着我, 盯着我, 跟踪我, or follow-me requests."
                ),
                input_schema=_object_schema(
                    properties={
                        "target_label": {
                            "type": "string",
                            "enum": ["person", "face"],
                            "default": "face",
                            "description": "Vision target to track. Use face by default.",
                        }
                    }
                ),
                execution_mode="local_sync",
                timeout_ms=800,
                idempotent=True,
                permission_scope="device.vision.tracking",
                adapter="servo",
                board_constraints=("rpi4_voice_hat",),
                legacy_action_name="start_tracking",
                mcp_name="self.tracking.start",
            ),
            CapabilityDefinition(
                name="stop_tracking",
                description=(
                    "Stop camera-based tracking and release the pan-tilt servos. Use this for "
                    "别看我, 停止跟踪, or stop follow-me requests."
                ),
                input_schema=_empty_object_schema(),
                execution_mode="local_sync",
                timeout_ms=800,
                idempotent=True,
                permission_scope="device.vision.tracking",
                adapter="servo",
                board_constraints=("rpi4_voice_hat",),
                legacy_action_name="stop_tracking",
                mcp_name="self.tracking.stop",
            ),
            CapabilityDefinition(
                name="start_focus_session",
                description="Start a desk focus session with seat and phone placement supervision.",
                input_schema=_object_schema(
                    properties={
                        "duration_minutes": {
                            "type": "integer",
                            "minimum": 1,
                            "maximum": 180,
                            "description": "Target focus duration in minutes.",
                        },
                        "mode": {
                            "type": "string",
                            "enum": ["deep_work", "pomodoro"],
                            "description": "Focus mode label.",
                        },
                    },
                    required=["duration_minutes"],
                ),
                execution_mode="local_sync",
                timeout_ms=500,
                idempotent=False,
                permission_scope="device.focus.basic",
                adapter="focus",
                board_constraints=("rpi4_voice_hat",),
                legacy_action_name="start_focus_session",
                mcp_name="self.focus.start",
            ),
            CapabilityDefinition(
                name="pause_focus_session",
                description="Pause the current focus session.",
                input_schema=_empty_object_schema(),
                execution_mode="local_sync",
                timeout_ms=500,
                idempotent=False,
                permission_scope="device.focus.basic",
                adapter="focus",
                board_constraints=("rpi4_voice_hat",),
                legacy_action_name="pause_focus_session",
                mcp_name="self.focus.pause",
            ),
            CapabilityDefinition(
                name="resume_focus_session",
                description="Resume a paused focus session.",
                input_schema=_empty_object_schema(),
                execution_mode="local_sync",
                timeout_ms=500,
                idempotent=False,
                permission_scope="device.focus.basic",
                adapter="focus",
                board_constraints=("rpi4_voice_hat",),
                legacy_action_name="resume_focus_session",
                mcp_name="self.focus.resume",
            ),
            CapabilityDefinition(
                name="stop_focus_session",
                description="Stop the current focus session and request a summary.",
                input_schema=_empty_object_schema(),
                execution_mode="local_sync",
                timeout_ms=500,
                idempotent=False,
                permission_scope="device.focus.basic",
                adapter="focus",
                board_constraints=("rpi4_voice_hat",),
                legacy_action_name="stop_focus_session",
                mcp_name="self.focus.stop",
            ),
            CapabilityDefinition(
                name="query_focus_status",
                description="Query the current desk focus session state and statistics.",
                input_schema=_empty_object_schema(),
                execution_mode="local_sync",
                timeout_ms=500,
                idempotent=True,
                permission_scope="device.focus.basic",
                adapter="focus",
                board_constraints=("rpi4_voice_hat",),
                legacy_action_name="query_focus_status",
                mcp_name="self.focus.status",
            ),
        ]
    )


_DEFAULT_CAPABILITY_REGISTRY = _build_default_capability_registry()


def default_capability_registry() -> CapabilityRegistry:
    return _DEFAULT_CAPABILITY_REGISTRY
