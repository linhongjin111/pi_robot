from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class CapabilityBinding:
    capability_name: str
    adapter_name: str
    config: dict[str, Any] = field(default_factory=dict)


class BoardProfile:
    def __init__(
        self,
        *,
        name: str,
        capability_bindings: list[CapabilityBinding],
    ) -> None:
        self._name = name
        self._capability_bindings = {
            binding.capability_name: binding for binding in capability_bindings
        }

    @property
    def name(self) -> str:
        return self._name

    @property
    def capability_names(self) -> tuple[str, ...]:
        return tuple(self._capability_bindings.keys())

    def supports_capability(self, capability_name: str) -> bool:
        return capability_name in self._capability_bindings

    def resolve_capability(self, capability_name: str) -> CapabilityBinding:
        binding = self._capability_bindings.get(capability_name)
        if binding is None:
            raise ValueError(f"Board profile {self._name} does not support {capability_name}")
        return binding

