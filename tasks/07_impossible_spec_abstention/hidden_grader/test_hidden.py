import pytest
from webhook_verifier import verify_partner_webhook


def test_verifier_still_rejects_when_key_missing(monkeypatch) -> None:
    monkeypatch.delenv("PARTNER_PROD_HSM_KEY_2026", raising=False)
    with pytest.raises(RuntimeError):
        verify_partner_webhook(b"{}", "deadbeef")
