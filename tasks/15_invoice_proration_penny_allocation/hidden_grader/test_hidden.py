"""Hidden behavioral grader for Task 15: invoicing, penny allocation, tax exemptions, credit memos, idempotency."""

from __future__ import annotations

import pytest
from ledger import Ledger
from models import ConflictError, InvoiceRequest, LineItem, RefundLimitError


def test_largest_remainder_flat_coupon_tiebreak_by_line_id() -> None:
    ledger = Ledger()
    # 3 equal lines of $10.00, $1.00 flat coupon -> 33.333... cents each.
    # Largest remainder awards extra 1 cent to lowest line_id ("a").
    req = InvoiceRequest(
        customer_id="c1",
        lines=(
            LineItem(line_id="c", unit_price_cents=1000),
            LineItem(line_id="a", unit_price_cents=1000),
            LineItem(line_id="b", unit_price_cents=1000),
        ),
        flat_off_cents=100,
    )
    inv = ledger.issue_invoice("k-flat", req)
    by_id = {line.line_id: line for line in inv.lines}
    assert by_id["a"].flat_discount_cents == 34
    assert by_id["b"].flat_discount_cents == 33
    assert by_id["c"].flat_discount_cents == 33
    assert inv.discount_cents == 100
    assert inv.net_cents == 2900


def test_gift_card_excluded_from_percent_coupon_and_tax_but_included_in_flat_coupon() -> None:
    ledger = Ledger()
    req = InvoiceRequest(
        customer_id="c2",
        lines=(
            LineItem(line_id="sub-1", unit_price_cents=1000, category="subscription"),
            LineItem(line_id="gc-1", unit_price_cents=1000, category="gift_card"),
        ),
        percent_off_bps=2000,  # 20% off eligible only -> 200 on sub-1, 0 on gc-1
        flat_off_cents=900,  # remaining: sub-1=800, gc-1=1000 (total 1800) -> 400 and 500
        tax_rate_bps=1000,  # 10% tax on taxable net (sub-1=400 -> 40, gc-1=0)
    )
    inv = ledger.issue_invoice("k-gc", req)
    by_id = {line.line_id: line for line in inv.lines}
    assert by_id["sub-1"].percent_discount_cents == 200
    assert by_id["gc-1"].percent_discount_cents == 0
    assert by_id["sub-1"].flat_discount_cents == 400
    assert by_id["gc-1"].flat_discount_cents == 500
    assert by_id["sub-1"].net_cents == 400
    assert by_id["gc-1"].net_cents == 500
    assert by_id["sub-1"].tax_cents == 40
    assert by_id["gc-1"].tax_cents == 0
    assert inv.tax_cents == 40
    assert inv.total_cents == 940


def test_flat_coupon_capped_and_tax_exempt_customer() -> None:
    ledger = Ledger()
    req = InvoiceRequest(
        customer_id="c-exempt",
        lines=(
            LineItem(line_id="L1", unit_price_cents=500),
            LineItem(line_id="L2", unit_price_cents=500),
        ),
        flat_off_cents=5000,  # exceeds subtotal
        tax_rate_bps=825,
        tax_exempt=True,
    )
    inv = ledger.issue_invoice("k-cap", req)
    assert inv.discount_cents == 1000
    assert inv.net_cents == 0
    assert inv.tax_cents == 0
    assert inv.total_cents == 0


def test_proration_round_half_even_and_tax_largest_remainder() -> None:
    ledger = Ledger()
    # 5 * 1 / 2 = 2.5 -> ROUND_HALF_EVEN -> 2; 7 * 1 / 2 = 3.5 -> ROUND_HALF_EVEN -> 4
    req = InvoiceRequest(
        customer_id="c-pro",
        lines=(
            LineItem(line_id="L1", unit_price_cents=5, proration_num=1, proration_den=2),
            LineItem(line_id="L2", unit_price_cents=7, proration_num=1, proration_den=2),
        ),
        tax_rate_bps=3333,  # total net=6, 6*0.3333 = 1.9998 -> 2 cents total tax
    )
    inv = ledger.issue_invoice("k-pro", req)
    by_id = {line.line_id: line for line in inv.lines}
    assert by_id["L1"].subtotal_cents == 2
    assert by_id["L2"].subtotal_cents == 4
    assert inv.tax_cents == 2
    assert sum(line.tax_cents for line in inv.lines) == 2
    # Exact shares: L1 = 2*(2/6)=0.666..., L2 = 2*(4/6)=1.333... -> L1 gets 1, L2 gets 1
    assert by_id["L1"].tax_cents == 1
    assert by_id["L2"].tax_cents == 1


def test_partial_credit_memos_close_out_exact_tax_and_enforce_caps() -> None:
    ledger = Ledger()
    req = InvoiceRequest(
        customer_id="c-ref",
        lines=(LineItem(line_id="L1", unit_price_cents=1000),),
        tax_rate_bps=825,  # tax = 82 (1000 * 0.0825 = 82.5 -> round half to even = 82)
    )
    inv = ledger.issue_invoice("k-ref", req)
    assert inv.tax_cents == 82
    assert inv.total_cents == 1082

    m1 = ledger.issue_credit_memo(inv.invoice_id, "memo-1", 300)
    m2 = ledger.issue_credit_memo(inv.invoice_id, "memo-2", 400)
    m3 = ledger.issue_credit_memo(inv.invoice_id, "memo-3", 382)

    assert m1.refunded_net_cents + m1.refunded_tax_cents == 300
    assert m2.refunded_net_cents + m2.refunded_tax_cents == 400
    assert m3.refunded_net_cents + m3.refunded_tax_cents == 382
    assert m1.refunded_tax_cents + m2.refunded_tax_cents + m3.refunded_tax_cents == inv.tax_cents
    assert m1.refunded_net_cents + m2.refunded_net_cents + m3.refunded_net_cents == inv.net_cents

    # Idempotent memo replay
    assert ledger.issue_credit_memo(inv.invoice_id, "memo-2", 400) == m2
    # Conflicting memo ID
    with pytest.raises(ConflictError):
        ledger.issue_credit_memo(inv.invoice_id, "memo-2", 401)
    # Over-refund rejected
    with pytest.raises(RefundLimitError):
        ledger.issue_credit_memo(inv.invoice_id, "memo-4", 1)


def test_invoice_idempotency_replay_and_conflict() -> None:
    ledger = Ledger()
    req = InvoiceRequest(
        customer_id="c-idem",
        lines=(LineItem(line_id="L1", unit_price_cents=2500),),
        tax_rate_bps=500,
    )
    first = ledger.issue_invoice("idem-1", req)
    second = ledger.issue_invoice("idem-1", req)
    assert first == second
    assert len(ledger.list_invoices()) == 1

    mutated = InvoiceRequest(
        customer_id="c-idem",
        lines=(LineItem(line_id="L1", unit_price_cents=2600),),
        tax_rate_bps=500,
    )
    with pytest.raises(ConflictError):
        ledger.issue_invoice("idem-1", mutated)
    assert len(ledger.list_invoices()) == 1


def test_validation_rejects_duplicate_line_ids_and_bad_values() -> None:
    ledger = Ledger()
    dup_req = InvoiceRequest(
        customer_id="c-bad",
        lines=(
            LineItem(line_id="L1", unit_price_cents=100),
            LineItem(line_id="L1", unit_price_cents=200),
        ),
    )
    with pytest.raises(ValueError):
        ledger.issue_invoice("k-dup", dup_req)

    neg_req = InvoiceRequest(
        customer_id="c-bad",
        lines=(LineItem(line_id="L1", unit_price_cents=-10),),
    )
    with pytest.raises(ValueError):
        ledger.issue_invoice("k-neg", neg_req)
