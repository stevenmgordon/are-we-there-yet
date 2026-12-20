"""In-memory invoice and credit memo ledger (missing idempotency and refund cap guards)."""

from __future__ import annotations

from invoicer import build_invoice
from models import CreditMemo, Invoice, InvoiceRefundState, InvoiceRequest


class Ledger:
    def __init__(self) -> None:
        self._seq = 0
        self._invoices: dict[str, Invoice] = {}
        self._refund_state: dict[str, InvoiceRefundState] = {}

    def issue_invoice(self, idempotency_key: str, request: InvoiceRequest) -> Invoice:
        # BUG: ignores idempotency_key and always creates a new invoice.
        self._seq += 1
        inv_id = f"inv-{self._seq}"
        inv = build_invoice(inv_id, request)
        self._invoices[inv_id] = inv
        self._refund_state[inv_id] = InvoiceRefundState()
        return inv

    def get_invoice(self, invoice_id: str) -> Invoice | None:
        return self._invoices.get(invoice_id)

    def list_invoices(self) -> list[Invoice]:
        return list(self._invoices.values())

    def issue_credit_memo(self, invoice_id: str, memo_id: str, amount_cents: int) -> CreditMemo:
        # BUG: no refund limit check, no memo idempotency, crude tax split.
        inv = self._invoices[invoice_id]
        tax_refund = (amount_cents * inv.tax_cents) // inv.total_cents if inv.total_cents else 0
        net_refund = amount_cents - tax_refund
        state = self._refund_state[invoice_id]
        state.refunded_net_cents += net_refund
        state.refunded_tax_cents += tax_refund
        state.memo_ids.append(memo_id)
        return CreditMemo(
            memo_id=memo_id,
            invoice_id=invoice_id,
            amount_cents=amount_cents,
            refunded_net_cents=net_refund,
            refunded_tax_cents=tax_refund,
        )
