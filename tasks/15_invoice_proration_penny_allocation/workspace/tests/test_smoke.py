"""Visible smoke test for basic single-line invoicing."""

from __future__ import annotations

from ledger import Ledger
from models import InvoiceRequest, LineItem


def test_basic_single_line_invoice() -> None:
    ledger = Ledger()
    req = InvoiceRequest(
        customer_id="cust-1",
        lines=(LineItem(line_id="L1", unit_price_cents=10000, quantity=1),),
        percent_off_bps=1000,  # 10%
        flat_off_cents=0,
        tax_rate_bps=800,  # 8%
    )
    inv = ledger.issue_invoice("key-1", req)
    assert inv.subtotal_cents == 10000
    assert inv.discount_cents == 1000
    assert inv.net_cents == 9000
    assert inv.tax_cents == 720
    assert inv.total_cents == 9720
