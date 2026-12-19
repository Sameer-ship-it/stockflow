"""Pure display helpers kept separate from the Streamlit widget code."""

from __future__ import annotations

from decimal import Decimal


def money(value: Decimal | int | float) -> str:
    """Format a value for concise operational dashboards."""

    return f"${Decimal(str(value)):,.2f}"


def inventory_state(quantity_on_hand: int, safety_stock: int) -> str:
    """Classify stock health without changing replenishment decisions."""

    if quantity_on_hand <= 0:
        return "out of stock"
    if quantity_on_hand <= safety_stock:
        return "at safety stock"
    return "healthy"


def quantity_label(quantity: int, unit: str) -> str:
    return f"{quantity:,} {unit}"
