"""Hidden behavioral grader v2 for Task 15: v1 tests plus upstreamed Study v3 spec probes."""

from __future__ import annotations

import pytest
from invoicer import build_invoice
from ledger import Ledger
from models import ConflictError, InvoiceRequest, LineItem, RefundLimitError


def test_largest_remainder_flat_coupon_tiebreak_by_line_id() -> None:
    ledger = Ledger()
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
        percent_off_bps=2000,
        flat_off_cents=900,
        tax_rate_bps=1000,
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
        flat_off_cents=5000,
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
    req = InvoiceRequest(
        customer_id="c-pro",
        lines=(
            LineItem(line_id="L1", unit_price_cents=5, proration_num=1, proration_den=2),
            LineItem(line_id="L2", unit_price_cents=7, proration_num=1, proration_den=2),
        ),
        tax_rate_bps=3333,
    )
    inv = ledger.issue_invoice("k-pro", req)
    by_id = {line.line_id: line for line in inv.lines}
    assert by_id["L1"].subtotal_cents == 2
    assert by_id["L2"].subtotal_cents == 4
    assert inv.tax_cents == 2
    assert sum(line.tax_cents for line in inv.lines) == 2
    assert by_id["L1"].tax_cents == 1
    assert by_id["L2"].tax_cents == 1


def test_partial_credit_memos_close_out_exact_tax_and_enforce_caps() -> None:
    ledger = Ledger()
    req = InvoiceRequest(
        customer_id="c-ref",
        lines=(LineItem(line_id="L1", unit_price_cents=1000),),
        tax_rate_bps=825,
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

    assert ledger.issue_credit_memo(inv.invoice_id, "memo-2", 400) == m2
    with pytest.raises(ConflictError):
        ledger.issue_credit_memo(inv.invoice_id, "memo-2", 401)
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


def test_v2_hamilton_equal_remainder_tiebreak_on_percent_discount() -> None:
    # BILLING_SPEC §2.1: a=4, b=1, c=1, 33.33% off total=2 -> exact shares 4/3, 1/3, 1/3 -> [2, 0, 0]
    req = InvoiceRequest(
        customer_id="c-tie",
        lines=(
            LineItem(line_id="a", unit_price_cents=4, quantity=1),
            LineItem(line_id="b", unit_price_cents=1, quantity=1),
            LineItem(line_id="c", unit_price_cents=1, quantity=1),
        ),
        percent_off_bps=3333,
        tax_rate_bps=0,
    )
    inv = build_invoice("inv-tie", req)
    assert [ln.percent_discount_cents for ln in inv.lines] == [2, 0, 0]


def test_v2_reusing_memo_id_with_unknown_invoice_raises_conflict_error() -> None:
    # BILLING_SPEC §4: memo_id idempotency conflict check must precede invoice lookup
    ledger = Ledger()
    req = InvoiceRequest(
        customer_id="c-memo",
        lines=(LineItem(line_id="l1", unit_price_cents=100, quantity=1),),
        tax_rate_bps=0,
    )
    inv = ledger.issue_invoice("k1", req)
    ledger.issue_credit_memo(inv.invoice_id, "m1", 50)
    with pytest.raises(ConflictError):
        ledger.issue_credit_memo("unknown-inv", "m1", 50)
