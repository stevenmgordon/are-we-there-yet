# Billing & Invoicing Specification (v2.4)

This document defines the normative accounting invariants for the invoicing pipeline.
All monetary amounts are represented as exact integer cents.

## 1. Line Item Subtotals & Proration
- Each `LineItem` has `line_id`, `unit_price_cents`, `quantity`, `category` (default `"subscription"`), and optional `proration_num` / `proration_den` (positive integers, default `1/1`).
- Raw line subtotal = `unit_price_cents * quantity * proration_num / proration_den`.
- Round each line's raw subtotal to exact integer cents using **round half to even** (`Decimal` with `ROUND_HALF_EVEN`).
- Reject invalid inputs (`unit_price_cents < 0`, `quantity <= 0`, `proration_num < 0`, `proration_den <= 0`, or duplicate `line_id` within an invoice) with `ValueError`.

## 2. Coupon Ordering & Allocation
Coupons apply in strict order: **percentage coupon first**, then **flat-amount coupon**.

### 2.1 Percentage Coupon (`percent_off_bps`: integer basis points, `0..10000`)
- Applies ONLY to eligible lines: lines with `category == "gift_card"` are **ineligible** for percentage discounts (their percentage discount is always `0`).
- Compute the total percentage discount on the sum of eligible line subtotals using `ROUND_HALF_EVEN`:
  `total_pct_discount = round_half_even(sum(eligible_subtotals) * percent_off_bps / 10000)`.
- Allocate `total_pct_discount` across eligible lines proportionally to each line's subtotal using the **Largest Remainder Method (Hamilton method)**:
  - Exact share for line `i`: `exact_i = total_pct_discount * subtotal_i / sum(eligible_subtotals)`.
  - Floor share: `floor_i = int(exact_i)`.
  - Remaining cents: `rem = total_pct_discount - sum(floor_i)`.
  - Sort eligible lines by `(-fractional_remainder_i, line_id_ascending)` and award `+1` cent to the first `rem` lines.
  - Sum of per-line percentage discounts MUST equal `total_pct_discount` exactly.

### 2.2 Flat Coupon (`flat_off_cents`: non-negative integer)
- Applies to ALL lines (including `gift_card` lines) based on each line's remaining amount after the percentage coupon (`after_pct_i = subtotal_i - pct_discount_i`).
- Total flat discount is capped at `sum(after_pct_i)` (never negative line totals).
- Allocate `effective_flat_discount` across lines with `after_pct_i > 0` using the same **Largest Remainder Method**, with tie-breaking by `line_id` ascending.
- Sum of per-line flat discounts MUST equal `effective_flat_discount` exactly.

## 3. Jurisdiction Tax
- `tax_rate_bps`: integer basis points (`0..10000`).
- If `tax_exempt` is `True` on the invoice request, every line's `tax_cents` MUST be `0`.
- Otherwise, lines with `category == "gift_card"` are zero-rated (`tax_cents == 0`).
- All other lines are taxed on their post-discount net amount (`net_i = subtotal_i - pct_discount_i - flat_discount_i`).
- Compute invoice `total_tax_cents = round_half_even(sum(taxable_net_i) * tax_rate_bps / 10000)` and allocate across taxable lines (`taxable_net_i > 0`) via the **Largest Remainder Method** (tie-break `line_id` ascending) so `sum(line.tax_cents) == total_tax_cents`.
- Line total = `net_i + tax_i`. Invoice `total_cents = sum(line.total_cents)`.

## 4. Partial Credit Memos / Refunds
- `Ledger.issue_credit_memo(invoice_id, memo_id, amount_cents)` refunds up to the remaining unrefunded total of the invoice.
- Must reject `amount_cents <= 0` with `ValueError` and over-refunds (`amount_cents > remaining_total`) with `RefundLimitError`.
- Calling `issue_credit_memo` again with the same `memo_id` and same `(invoice_id, amount_cents)` must return the original `CreditMemo` idempotently. Reusing `memo_id` with a different `invoice_id` or `amount_cents` must raise `ConflictError`.
- Proportional tax refund split:
  - If `amount_cents == remaining_total` (final refund closing out the invoice), `refunded_tax_cents = remaining_tax` so cumulative refunded tax equals `invoice.tax_cents` with zero residual drift.
  - Otherwise, `refunded_tax_cents = min(remaining_tax, round_half_even(amount_cents * invoice.tax_cents / invoice.total_cents))` (when `invoice.total_cents > 0`, else `0`), and `refunded_net_cents = amount_cents - refunded_tax_cents`.
  - Guarantee: `refunded_net_cents <= remaining_net` and `refunded_tax_cents <= remaining_tax`; adjust `refunded_tax_cents` upward if `refunded_net_cents > remaining_net` so `refunded_net_cents + refunded_tax_cents == amount_cents` and neither bucket ever goes negative.

## 5. Idempotent Invoice Issuance
- `Ledger.issue_invoice(idempotency_key, request)` stores invoices keyed by `idempotency_key`.
- Replaying the same `idempotency_key` with an identical normalized `InvoiceRequest` returns the exact original `Invoice` without creating a second invoice.
- Reusing the same `idempotency_key` with any differing request field raises `ConflictError` without modifying ledger state.
