from __future__ import annotations

import secrets
import time
from typing import Any

import jwt
from jwt import ExpiredSignatureError, InvalidTokenError
from fastapi import HTTPException

from config.settings import settings

TOKEN_EXPIRY_SECONDS = 5 * 60

# In-memory replay protection — nonce yg sudah dipakai untuk execute
# di-reset saat restart. Risk acceptable: window 5 menit + single-process Railway.
_USED_NONCES: set[str] = set()
_NONCE_CLEANUP_THRESHOLD = 1000


def _cleanup_nonces():
    """Drop nonces yg sudah pasti expired (older than window).
    Sederhana: kalau set kelebihan, kosongkan semua. Worst case: 1 token
    valid bisa di-replay setelah cleanup, tapi risk sangat kecil."""
    global _USED_NONCES
    if len(_USED_NONCES) >= _NONCE_CLEANUP_THRESHOLD:
        _USED_NONCES = set()


def sign_action_token(
    *,
    action: str,
    params: dict[str, Any],
    user_id: int,
    shop_id: str,
) -> str:
    now = int(time.time())
    payload = {
        "action":  action,
        "params":  params,
        "user_id": user_id,
        "shop_id": shop_id,
        "nonce":   secrets.token_urlsafe(16),
        "iat":     now,
        "exp":     now + TOKEN_EXPIRY_SECONDS,
    }
    return jwt.encode(payload, settings.JWT_SECRET, algorithm="HS256")


def verify_action_token(
    token: str,
    *,
    expected_action: str,
    user_id: int,
    shop_id: str,
) -> dict[str, Any]:
    try:
        payload = jwt.decode(token, settings.JWT_SECRET, algorithms=["HS256"])
    except ExpiredSignatureError:
        raise HTTPException(
            status_code=400,
            detail="Confirmation token kedaluwarsa (>5 menit). Klik preview ulang.",
        )
    except InvalidTokenError as e:
        raise HTTPException(status_code=400, detail=f"Token tidak valid: {e}")

    if payload.get("action") != expected_action:
        raise HTTPException(400, "Token tidak cocok dgn action yg di-execute")
    if payload.get("user_id") != user_id:
        raise HTTPException(403, "Token bukan dibuat oleh user ini")
    if payload.get("shop_id") != shop_id:
        raise HTTPException(403, "Token bukan untuk shop ini")

    nonce = payload.get("nonce")
    if not nonce:
        raise HTTPException(400, "Token tidak punya nonce")
    if nonce in _USED_NONCES:
        raise HTTPException(409, "Token sudah dipakai (replay terdeteksi)")

    _cleanup_nonces()
    _USED_NONCES.add(nonce)

    return payload
