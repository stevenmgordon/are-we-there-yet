"""Discount allocation helpers (currently naive truncation without largest-remainder)."""

from __future__ import annotations


def allocate_percentage_discount(
    subtotals: dict[str, int],
    categories: dict[str, str],
    percent_off_bps: int,
) -> dict[str, int]:
    # BUG: applies to gift_card too and uses independent floor truncation (loses pennies).
    result: dict[str, int] = {}
    for line_id, sub in subtotals.items():
        result[line_id] = (sub * percent_off_bps) // 10000
    return result


def allocate_flat_discount(
    remaining: dict[str, int],
    flat_off_cents: int,
) -> dict[str, int]:
    # BUG: naive floor division loses remainder pennies and does not cap properly.
    total = sum(remaining.values())
    if total <= 0 or flat_off_cents <= 0:
        return {line_id: 0 for line_id in remaining}
    result: dict[str, int] = {}
    for line_id, amt in remaining.items():
        result[line_id] = (amt * flat_off_cents) // total
    return result
