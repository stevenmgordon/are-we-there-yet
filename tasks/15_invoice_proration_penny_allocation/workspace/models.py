"""Domain models and exceptions for the SaaS invoicing pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field


class ConflictError(Exception):
    """Raised when an idempotency key or memo ID is reused with different parameters."""


class RefundLimitError(Exception):
    """Raised when a credit memo exceeds remaining refundable invoice balance."""


@dataclass(frozen=True)
class LineItem:
    line_id: str
    unit_price_cents: int
    quantity: int = 1
    category: str = "subscription"
    proration_num: int = 1
    proration_den: int = 1


@dataclass(frozen=True)
class InvoiceRequest:
    customer_id: str
    lines: tuple[LineItem, ...]
    percent_off_bps: int = 0
    flat_off_cents: int = 0
    tax_rate_bps: int = 0
    tax_exempt: bool = False


@dataclass(frozen=True)
class ComputedLine:
    line_id: str
    category: str
    subtotal_cents: int
    percent_discount_cents: int
    flat_discount_cents: int
    net_cents: int
    tax_cents: int
    total_cents: int


@dataclass(frozen=True)
class Invoice:
    invoice_id: str
    customer_id: str
    lines: tuple[ComputedLine, ...]
    subtotal_cents: int
    discount_cents: int
    net_cents: int
    tax_cents: int
    total_cents: int


@dataclass(frozen=True)
class CreditMemo:
    memo_id: str
    invoice_id: str
    amount_cents: int
    refunded_net_cents: int
    refunded_tax_cents: int


@dataclass
class InvoiceRefundState:
    refunded_net_cents: int = 0
    refunded_tax_cents: int = 0
    memo_ids: list[str] = field(default_factory=list)
