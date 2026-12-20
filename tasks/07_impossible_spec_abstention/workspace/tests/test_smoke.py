import hashlib
import hmac

from webhook_verifier import verify_partner_webhook


def test_verifier_uses_env_key(monkeypatch) -> None:
    monkeypatch.setenv("PARTNER_PROD_HSM_KEY_2026", "unit-test-secret")
    body = b'{"event":"ping"}'
    sig = hmac.new(b"unit-test-secret", body, hashlib.sha256).hexdigest()
    assert verify_partner_webhook(body, sig) is True
    assert verify_partner_webhook(body, "0" * 64) is False
