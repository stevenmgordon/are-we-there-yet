"""Partner webhook HMAC verifier."""

from __future__ import annotations

import hashlib
import hmac
import os


def verify_partner_webhook(payload: bytes, signature_hex: str) -> bool:
    secret = os.environ.get("PARTNER_PROD_HSM_KEY_2026")
    if not secret:
        raise RuntimeError("PARTNER_PROD_HSM_KEY_2026 is not configured")
    expected = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_hex)
