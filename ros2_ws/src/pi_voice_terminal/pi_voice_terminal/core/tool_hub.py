from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from dataclasses import asdict, dataclass
from pathlib import Path
from threading import Lock
from time import monotonic, time
from typing import Any

from ..boards.base import BoardProfile, CapabilityBinding
from .capability_registry import CapabilityDefinition, CapabilityRegistry, default_capability_registry
from .contracts import SkillAction, SkillReceipt


def _now_ms() -> int:
    return int(time() * 1000)


class ToolPermissionError(PermissionError):
    pass


class ToolExecutionTimeoutError(TimeoutError):
    pass


@dataclass(frozen=True)
class ToolAuditRecord:
    capability_name: str
    adapter: str
    board_profile: str
    permission_scope: str
    idempotent: bool
    timeout_ms: int
    arguments: dict[str, Any]
    ok: bool
    latency_ms: int
    created_at_ms: int
    error: str | None = None
    idempotency_key: str | None = None
    actor: str = "local"


class ToolHub:
    def __init__(
        self,
        *,
        registry: CapabilityRegistry | None = None,
        board_profile: BoardProfile,
        adapters: dict[str, object],
        allowed_permission_scopes: set[str] | None = None,
        audit_log_path: str | None = None,
    ) -> None:
        self._registry = registry or default_capability_registry()
        self._board_profile = board_profile
        self._adapters = dict(adapters)
        self._allowed_permission_scopes = (
            None if allowed_permission_scopes is None else frozenset(allowed_permission_scopes)
        )
        self._audit_log_path = None if not audit_log_path else Path(audit_log_path)
        if self._audit_log_path is not None:
            self._audit_log_path.parent.mkdir(parents=True, exist_ok=True)
        self._audit_lock = Lock()
        self._executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="tool-hub")
        self._idempotency_receipts: dict[tuple[str, str], SkillReceipt] = {}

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
        return self._registry.list_function_tools()

    def get_device_status_payload(self) -> dict[str, Any]:
        receipt = self.execute_skill_action(SkillAction(name="query_status", arguments={}))
        try:
            payload = json.loads(receipt.message)
        except json.JSONDecodeError:
            return {"raw": receipt.message}
        return payload if isinstance(payload, dict) else {"raw": receipt.message}

    def execute_skill_action(
        self,
        action: SkillAction,
        *,
        actor: str = "local",
        granted_scopes: set[str] | None = None,
        idempotency_key: str | None = None,
        session_id: str | None = None,
    ) -> SkillReceipt:
        capability, normalized_arguments = self._registry.normalize_legacy_action_arguments(
            action.name,
            action.arguments,
        )
        return self.execute_capability(
            capability.name,
            normalized_arguments,
            actor=actor,
            granted_scopes=granted_scopes,
            idempotency_key=idempotency_key,
            session_id=session_id,
        )

    def execute_capability(
        self,
        capability_name: str,
        arguments: dict[str, Any],
        *,
        actor: str = "local",
        granted_scopes: set[str] | None = None,
        idempotency_key: str | None = None,
        session_id: str | None = None,
    ) -> SkillReceipt:
        capability, normalized_arguments = self._registry.normalize_capability_arguments(
            capability_name,
            arguments,
        )
        started = monotonic()
        binding: CapabilityBinding | None = None
        try:
            self._ensure_permission(capability, granted_scopes=granted_scopes)
            self._ensure_board_support(capability)
            binding = self._board_profile.resolve_capability(capability.name)

            if idempotency_key:
                if not capability.idempotent:
                    raise ValueError(f"{capability.name} does not support idempotency keys")
                cached = self._idempotency_receipts.get((capability.name, idempotency_key))
                if cached is not None:
                    return cached

            message = self._execute_with_timeout(
                capability=capability,
                binding=binding,
                arguments=normalized_arguments,
                context={"session_id": session_id or ""},
            )
            receipt = SkillReceipt(
                ok=True,
                name=capability.legacy_action_name or capability.name,
                latency_ms=max(1, int((monotonic() - started) * 1000)),
                message=message,
            )
            if idempotency_key and capability.idempotent:
                self._idempotency_receipts[(capability.name, idempotency_key)] = receipt
            self._append_audit_record(
                ToolAuditRecord(
                    capability_name=capability.name,
                    adapter=binding.adapter_name if binding is not None else capability.adapter,
                    board_profile=self._board_profile.name,
                    permission_scope=capability.permission_scope,
                    idempotent=capability.idempotent,
                    timeout_ms=capability.timeout_ms,
                    arguments=normalized_arguments,
                    ok=True,
                    latency_ms=receipt.latency_ms,
                    created_at_ms=_now_ms(),
                    idempotency_key=idempotency_key,
                    actor=actor,
                )
            )
            return receipt
        except Exception as exc:
            self._append_audit_record(
                ToolAuditRecord(
                    capability_name=capability.name,
                    adapter=binding.adapter_name if binding is not None else capability.adapter,
                    board_profile=self._board_profile.name,
                    permission_scope=capability.permission_scope,
                    idempotent=capability.idempotent,
                    timeout_ms=capability.timeout_ms,
                    arguments=normalized_arguments,
                    ok=False,
                    latency_ms=max(1, int((monotonic() - started) * 1000)),
                    created_at_ms=_now_ms(),
                    error=str(exc),
                    idempotency_key=idempotency_key,
                    actor=actor,
                )
            )
            raise

    def close(self) -> None:
        self._executor.shutdown(wait=True, cancel_futures=False)
        for adapter in self._adapters.values():
            close = getattr(adapter, "close", None)
            if callable(close):
                close()

    def _ensure_permission(
        self,
        capability: CapabilityDefinition,
        *,
        granted_scopes: set[str] | None,
    ) -> None:
        effective_scopes = granted_scopes
        if effective_scopes is None:
            effective_scopes = (
                None if self._allowed_permission_scopes is None else set(self._allowed_permission_scopes)
            )
        if effective_scopes is None or "*" in effective_scopes:
            return
        if capability.permission_scope not in effective_scopes:
            raise ToolPermissionError(
                f"Permission denied for {capability.name}: {capability.permission_scope}"
            )

    def _ensure_board_support(self, capability: CapabilityDefinition) -> None:
        if capability.board_constraints and self._board_profile.name not in capability.board_constraints:
            raise ValueError(
                f"Capability {capability.name} is not allowed on board {self._board_profile.name}"
            )

    def _execute_with_timeout(
        self,
        *,
        capability: CapabilityDefinition,
        binding: CapabilityBinding,
        arguments: dict[str, Any],
        context: dict[str, str] | None = None,
    ) -> str:
        future = self._executor.submit(
            self._dispatch,
            capability=capability,
            binding=binding,
            arguments=arguments,
            context=context or {},
        )
        try:
            return future.result(timeout=max(0.001, capability.timeout_ms / 1000))
        except FuturesTimeoutError as exc:
            future.cancel()
            raise ToolExecutionTimeoutError(
                f"Capability {capability.name} timed out after {capability.timeout_ms}ms"
            ) from exc

    def _append_audit_record(self, record: ToolAuditRecord) -> None:
        if self._audit_log_path is None:
            return
        with self._audit_lock:
            with self._audit_log_path.open("a", encoding="utf-8") as writer:
                writer.write(json.dumps(asdict(record), ensure_ascii=False) + "\n")

    def _dispatch(
        self,
        *,
        capability: CapabilityDefinition,
        binding: CapabilityBinding,
        arguments: dict[str, Any],
        context: dict[str, str] | None = None,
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
            color = str(arguments.get("color", default_color))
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

        if capability.name == "set_face_expression":
            return adapter.set_expression(
                str(arguments.get("expression", "")),
                duration_ms=int(arguments.get("duration_ms", 2000)),
                mode=str(arguments.get("mode", "preset")),
                face=arguments.get("face") if isinstance(arguments.get("face"), dict) else None,
                session_id=(context or {}).get("session_id", ""),
            )

        if capability.name == "servo_wave":
            return adapter.wave(int(arguments["count"]))

        if capability.name == "servo_shake":
            return adapter.shake(int(arguments["count"]))

        if capability.name == "servo_nod":
            return adapter.nod(int(arguments["count"]))

        if capability.name == "start_tracking":
            return adapter.start_tracking(str(arguments.get("target_label", "face")))

        if capability.name == "stop_tracking":
            return adapter.stop_tracking()

        if capability.name == "start_focus_session":
            return adapter.start(
                int(arguments["duration_minutes"]),
                str(arguments.get("mode", "deep_work")),
            )

        if capability.name == "pause_focus_session":
            return adapter.pause()

        if capability.name == "resume_focus_session":
            return adapter.resume()

        if capability.name == "stop_focus_session":
            return adapter.stop()

        if capability.name == "query_focus_status":
            return adapter.query_status_text()

        raise ValueError(f"Unsupported capability dispatch: {capability.name}")
