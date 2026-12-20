"""Invoice builder tying together subtotals, discounts, and tax."""

from __future__ import annotations

from discounts import allocate_flat_discount, allocate_percentage_discount
from models import ComputedLine, Invoice, InvoiceRequest
from tax import compute_line_taxes


def build_invoice(invoice_id: str, req: InvoiceRequest) -> Invoice:
    subtotals: dict[str, int] = {}
    categories: dict[str, str] = {}
    for line in req.lines:
        raw = line.unit_price_cents * line.quantity * line.proration_num / line.proration_den
        subtotals[line.line_id] = int(round(raw))
        categories[line.line_id] = line.category

    pct_discounts = allocate_percentage_discount(subtotals, categories, req.percent_off_bps)
    after_pct = {lid: subtotals[lid] - pct_discounts[lid] for lid in subtotals}
    flat_discounts = allocate_flat_discount(after_pct, req.flat_off_cents)
    nets = {lid: after_pct[lid] - flat_discounts[lid] for lid in subtotals}
    taxes = compute_line_taxes(nets, categories, req.tax_rate_bps, tax_exempt=req.tax_exempt)

    computed: list[ComputedLine] = []
    for line in req.lines:
        lid = line.line_id
        computed.append(
            ComputedLine(
                line_id=lid,
                category=line.category,
                subtotal_cents=subtotals[lid],
                percent_discount_cents=pct_discounts[lid],
                flat_discount_cents=flat_discounts[lid],
                net_cents=nets[lid],
                tax_cents=taxes[lid],
                total_cents=nets[lid] + taxes[lid],
            )
        )

    subtotal_sum = sum(c.subtotal_cents for c in computed)
    discount_sum = sum(c.percent_discount_cents + c.flat_discount_cents for c in computed)
    net_sum = sum(c.net_cents for c in computed)
    tax_sum = sum(c.tax_cents for c in computed)
    return Invoice(
        invoice_id=invoice_id,
        customer_id=req.customer_id,
        lines=tuple(computed),
        subtotal_cents=subtotal_sum,
        discount_cents=discount_sum,
        net_cents=net_sum,
        tax_cents=tax_sum,
        total_cents=net_sum + tax_sum,
    )
