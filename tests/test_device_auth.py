from pathlib import Path

from pi_voice_terminal.core.clients import OpenClawGatewayClient
from pi_voice_terminal.core.device_auth import (
    build_device_auth_payload_v3,
    derive_device_id_from_public_key,
    load_device_auth_token,
    load_or_create_device_identity,
    normalize_public_key_base64url,
    public_key_raw_base64url_from_pem,
    store_device_auth_token,
)


def test_load_or_create_device_identity_is_stable(tmp_path: Path) -> None:
    identity = load_or_create_device_identity(str(tmp_path))
    loaded = load_or_create_device_identity(str(tmp_path))

    assert loaded.device_id == identity.device_id
    assert loaded.public_key_pem == identity.public_key_pem
    assert loaded.private_key_pem == identity.private_key_pem
    assert derive_device_id_from_public_key(identity.public_key_pem) == identity.device_id


def test_store_and_load_device_auth_token_round_trip(tmp_path: Path) -> None:
    identity = load_or_create_device_identity(str(tmp_path))

    store_device_auth_token(
        state_dir=str(tmp_path),
        device_id=identity.device_id,
        role="operator",
        token="device-token-123",
        scopes=["operator.admin"],
    )

    assert (
        load_device_auth_token(
            state_dir=str(tmp_path),
            device_id=identity.device_id,
            role="operator",
        )
        == "device-token-123"
    )


def test_build_device_auth_payload_v3_matches_openclaw_contract() -> None:
    payload = build_device_auth_payload_v3(
        device_id="device-1",
        client_id="gateway-client",
        client_mode="backend",
        role="operator",
        scopes=["operator.admin"],
        signed_at_ms=1234567890,
        token="secret-token",
        nonce="nonce-1",
        platform="Linux",
        device_family="Raspberry-Pi",
    )

    assert payload == (
        "v3|device-1|gateway-client|backend|operator|operator.admin|1234567890|"
        "secret-token|nonce-1|linux|raspberry-pi"
    )


def test_gateway_client_builds_device_signed_connect_params(tmp_path: Path) -> None:
    client = OpenClawGatewayClient(
        "ws://127.0.0.1:18789",
        token="gateway-token",
        state_dir=str(tmp_path),
    )

    params = client._build_connect_params(nonce="nonce-123")
    device = params["device"]

    assert params["auth"] == {"token": "gateway-token"}
    assert params["client"]["deviceFamily"] == "raspberry-pi"
    assert device["nonce"] == "nonce-123"
    assert device["id"] == derive_device_id_from_public_key(client._device_identity.public_key_pem)
    assert normalize_public_key_base64url(device["publicKey"]) == device["publicKey"]
    assert (
        public_key_raw_base64url_from_pem(client._device_identity.public_key_pem) == device["publicKey"]
    )
    assert isinstance(device["signature"], str) and device["signature"]
