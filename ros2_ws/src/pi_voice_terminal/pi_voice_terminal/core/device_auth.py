from __future__ import annotations

import hashlib
import json
import os
import time
import base64
from dataclasses import dataclass
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


@dataclass(frozen=True)
class DeviceIdentity:
    device_id: str
    public_key_pem: str
    private_key_pem: str


def _base64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _base64url_decode(value: str) -> bytes:
    padding = "=" * ((4 - len(value) % 4) % 4)
    return base64.urlsafe_b64decode(f"{value}{padding}".encode("ascii"))


def _normalize_device_metadata_for_auth(value: str | None) -> str:
    trimmed = (value or "").strip()
    if not trimmed:
        return ""
    return "".join(chr(ord(char) + 32) if "A" <= char <= "Z" else char for char in trimmed)


def _normalize_role(role: str) -> str:
    return role.strip()


def _normalize_scopes(scopes: list[str]) -> list[str]:
    normalized = {scope.strip() for scope in scopes if scope.strip()}
    if "operator.admin" in normalized:
        normalized.update({"operator.read", "operator.write"})
    elif "operator.write" in normalized:
        normalized.add("operator.read")
    return sorted(normalized)


def _ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def _write_private_json(path: Path, payload: dict[str, object]) -> None:
    _ensure_parent(path)
    path.write_text(f"{json.dumps(payload, ensure_ascii=False, indent=2)}\n", encoding="utf-8")
    os.chmod(path, 0o600)


def _load_json(path: Path) -> dict[str, object] | None:
    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    return raw if isinstance(raw, dict) else None


def _identity_path(state_dir: str) -> Path:
    return Path(state_dir) / "identity" / "device.json"


def _token_store_path(state_dir: str) -> Path:
    return Path(state_dir) / "identity" / "device-auth.json"


def _raw_public_key_bytes(public_key_pem: str) -> bytes:
    public_key = serialization.load_pem_public_key(public_key_pem.encode("utf-8"))
    return public_key.public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )


def public_key_raw_base64url_from_pem(public_key_pem: str) -> str:
    return _base64url_encode(_raw_public_key_bytes(public_key_pem))


def derive_device_id_from_public_key(public_key_pem: str) -> str:
    return hashlib.sha256(_raw_public_key_bytes(public_key_pem)).hexdigest()


def generate_device_identity() -> DeviceIdentity:
    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key()
    public_key_pem = public_key.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("utf-8")
    private_key_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")
    return DeviceIdentity(
        device_id=derive_device_id_from_public_key(public_key_pem),
        public_key_pem=public_key_pem,
        private_key_pem=private_key_pem,
    )


def load_or_create_device_identity(state_dir: str) -> DeviceIdentity:
    path = _identity_path(state_dir)
    payload = _load_json(path)
    if payload:
        public_key_pem = payload.get("publicKeyPem")
        private_key_pem = payload.get("privateKeyPem")
        if isinstance(public_key_pem, str) and isinstance(private_key_pem, str):
            device_id = derive_device_id_from_public_key(public_key_pem)
            identity = DeviceIdentity(
                device_id=device_id,
                public_key_pem=public_key_pem,
                private_key_pem=private_key_pem,
            )
            if payload.get("deviceId") != device_id:
                _write_private_json(
                    path,
                    {
                        "version": 1,
                        "deviceId": identity.device_id,
                        "publicKeyPem": identity.public_key_pem,
                        "privateKeyPem": identity.private_key_pem,
                        "createdAtMs": payload.get("createdAtMs"),
                    },
                )
            return identity

    identity = generate_device_identity()
    _write_private_json(
        path,
        {
            "version": 1,
            "deviceId": identity.device_id,
            "publicKeyPem": identity.public_key_pem,
            "privateKeyPem": identity.private_key_pem,
            "createdAtMs": int(time.time() * 1000),
        },
    )
    return identity


def sign_device_payload(private_key_pem: str, payload: str) -> str:
    private_key = serialization.load_pem_private_key(private_key_pem.encode("utf-8"), password=None)
    return _base64url_encode(private_key.sign(payload.encode("utf-8")))


def build_device_auth_payload_v3(
    *,
    device_id: str,
    client_id: str,
    client_mode: str,
    role: str,
    scopes: list[str],
    signed_at_ms: int,
    token: str | None,
    nonce: str,
    platform: str | None,
    device_family: str | None,
) -> str:
    return "|".join(
        [
            "v3",
            device_id,
            client_id,
            client_mode,
            role,
            ",".join(scopes),
            str(signed_at_ms),
            token or "",
            nonce,
            _normalize_device_metadata_for_auth(platform),
            _normalize_device_metadata_for_auth(device_family),
        ]
    )


def load_device_auth_token(*, state_dir: str, device_id: str, role: str) -> str | None:
    payload = _load_json(_token_store_path(state_dir))
    if not payload or payload.get("deviceId") != device_id:
        return None
    tokens = payload.get("tokens")
    if not isinstance(tokens, dict):
        return None
    entry = tokens.get(_normalize_role(role))
    if not isinstance(entry, dict):
        return None
    token = entry.get("token")
    return token if isinstance(token, str) and token.strip() else None


def store_device_auth_token(
    *,
    state_dir: str,
    device_id: str,
    role: str,
    token: str,
    scopes: list[str],
) -> None:
    path = _token_store_path(state_dir)
    payload = _load_json(path)
    existing_tokens = payload.get("tokens") if isinstance(payload, dict) else None
    tokens = dict(existing_tokens) if isinstance(existing_tokens, dict) else {}
    tokens[_normalize_role(role)] = {
        "token": token,
        "role": _normalize_role(role),
        "scopes": _normalize_scopes(scopes),
        "updatedAtMs": int(time.time() * 1000),
    }
    _write_private_json(
        path,
        {
            "version": 1,
            "deviceId": device_id,
            "tokens": tokens,
        },
    )


def normalize_public_key_base64url(public_key: str) -> str | None:
    try:
        return _base64url_encode(_base64url_decode(public_key))
    except Exception:
        return None
