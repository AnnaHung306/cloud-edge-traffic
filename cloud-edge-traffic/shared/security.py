from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import time
from typing import Any


def _encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def issue_emergency_token(
    secret: str,
    vehicle_id: str,
    intersection_ids: list[str],
    ttl_seconds: int = 300,
    now_seconds: int | None = None,
) -> str:
    now = int(time.time() if now_seconds is None else now_seconds)
    payload = {
        "vehicle_id": vehicle_id,
        "intersection_ids": sorted(set(intersection_ids)),
        "issued_at": now,
        "expires_at": now + max(1, ttl_seconds),
        "scope": "emergency_priority",
    }
    encoded = _encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode())
    signature = _encode(hmac.new(secret.encode(), encoded.encode(), hashlib.sha256).digest())
    return f"{encoded}.{signature}"


def verify_emergency_token(
    token: str,
    secret: str,
    vehicle_id: str,
    intersection_id: str,
    now_seconds: int | None = None,
) -> dict[str, Any]:
    try:
        if not isinstance(token, str):
            raise TypeError("invalid emergency token")
        encoded, supplied_signature = token.split(".", 1)
        expected = _encode(hmac.new(secret.encode(), encoded.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(expected, supplied_signature):
            raise ValueError("invalid signature")
        payload = json.loads(_decode(encoded))
        if not isinstance(payload, dict):
            raise TypeError("invalid emergency token")
        expiry = int(payload.get("expires_at", 0))
    except (ValueError, TypeError, UnicodeDecodeError, binascii.Error) as exc:
        raise ValueError("invalid emergency token") from exc

    now = int(time.time() if now_seconds is None else now_seconds)
    if payload.get("scope") != "emergency_priority":
        raise ValueError("invalid token scope")
    if payload.get("vehicle_id") != vehicle_id:
        raise ValueError("token vehicle mismatch")
    if intersection_id not in payload.get("intersection_ids", []):
        raise ValueError("token intersection mismatch")
    if now >= expiry:
        raise ValueError("expired emergency token")
    return payload
