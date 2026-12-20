"""Jurisdiction tax calculation (currently ignores tax_exempt and gift_card rules)."""

from __future__ import annotations


def compute_line_taxes(
    net_amounts: dict[str, int],
    categories: dict[str, str],
    tax_rate_bps: int,
    *,
    tax_exempt: bool = False,
) -> dict[str, int]:
    # BUG: ignores tax_exempt / gift_card and rounds independently instead of largest remainder.
    result: dict[str, int] = {}
    for line_id, net in net_amounts.items():
        result[line_id] = round(net * tax_rate_bps / 10000)
    return result
