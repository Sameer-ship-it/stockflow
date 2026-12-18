"""Operational inventory reporting calculated from transactional data."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models import Inventory, Product, Sale, SaleLine, utc_now


@dataclass(frozen=True)
class InventoryReportRow:
    product_id: int
    sku: str
    product_name: str
    quantity_on_hand: int
    unit_cost: Decimal
    inventory_value: Decimal
    average_daily_sales: Decimal
    stock_cover_days: Decimal | None
    velocity_classification: str


def inventory_report(session: Session, settings: Settings | None = None) -> list[InventoryReportRow]:
    """Return stock value and demand velocity based on the configured lookback."""

    settings = settings or get_settings()
    since = utc_now() - timedelta(days=settings.sales_lookback_days)
    sales_by_product = dict(
        session.execute(
            select(SaleLine.product_id, func.coalesce(func.sum(SaleLine.quantity), 0))
            .join(Sale, Sale.id == SaleLine.sale_id)
            .where(Sale.occurred_at >= since)
            .group_by(SaleLine.product_id)
        ).all()
    )
    rows: list[InventoryReportRow] = []
    for product, inventory in session.execute(select(Product, Inventory).join(Inventory).order_by(Product.sku)):
        total_sold = int(sales_by_product.get(product.id, 0))
        daily = (Decimal(total_sold) / Decimal(settings.sales_lookback_days)).quantize(Decimal("0.01"))
        if total_sold == 0:
            velocity = "no_sales"
            cover = None
        else:
            velocity = "fast" if daily >= Decimal("1") else "slow"
            cover = (Decimal(inventory.quantity_on_hand) / daily).quantize(Decimal("0.01"))
        rows.append(
            InventoryReportRow(
                product_id=product.id,
                sku=product.sku,
                product_name=product.name,
                quantity_on_hand=inventory.quantity_on_hand,
                unit_cost=product.unit_cost,
                inventory_value=(Decimal(inventory.quantity_on_hand) * product.unit_cost).quantize(Decimal("0.01")),
                average_daily_sales=daily,
                stock_cover_days=cover,
                velocity_classification=velocity,
            )
        )
    return rows
