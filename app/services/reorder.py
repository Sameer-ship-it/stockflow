"""Historical-demand replenishment recommendations."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from math import ceil

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models import AlertStatus, Inventory, Product, ReorderAlert, Sale, SaleLine, Supplier, utc_now


@dataclass(frozen=True)
class ReorderDecision:
    product_id: int
    sku: str
    on_hand: int
    average_daily_sales: Decimal
    lead_time_days: int
    reorder_point: int
    target_stock: int
    recommended_quantity: int
    used_fallback_demand: bool


def _demand_for_product(session: Session, product_id: int, settings: Settings) -> tuple[Decimal, bool]:
    """Return demand/day and whether a conservative fallback was required.

    An item needs sales on at least ``min_history_days`` *distinct calendar
    days* before its measured demand is trusted. New or sparse-history items
    use the documented configurable fallback rather than pretending demand is
    zero.
    """

    since = utc_now() - timedelta(days=settings.sales_lookback_days)
    total, active_days = session.execute(
        select(
            func.coalesce(func.sum(SaleLine.quantity), 0),
            func.count(func.distinct(func.date(Sale.occurred_at))),
        )
        .join(Sale, Sale.id == SaleLine.sale_id)
        .where(SaleLine.product_id == product_id, Sale.occurred_at >= since)
    ).one()
    if int(active_days) < settings.min_history_days or int(total) == 0:
        return Decimal(str(settings.fallback_daily_demand)), True
    return Decimal(str(total)) / Decimal(settings.sales_lookback_days), False


def evaluate_reorder_for_product(session: Session, product_id: int, settings: Settings | None = None) -> ReorderDecision:
    """Calculate an explainable reorder recommendation for one product."""

    settings = settings or get_settings()
    product, inventory, supplier = session.execute(
        select(Product, Inventory, Supplier)
        .join(Inventory, Inventory.product_id == Product.id)
        .outerjoin(Supplier, Supplier.id == Product.supplier_id)
        .where(Product.id == product_id)
    ).one()
    daily_demand, used_fallback = _demand_for_product(session, product.id, settings)
    lead_time = supplier.default_lead_time_days if supplier else product.lead_time_days
    safety_stock = product.safety_stock
    reorder_point = ceil(daily_demand * lead_time + safety_stock)
    target_stock = ceil(daily_demand * (lead_time + settings.review_period_days) + safety_stock)
    recommended = max(target_stock - inventory.quantity_on_hand, 0)
    return ReorderDecision(
        product_id=product.id,
        sku=product.sku,
        on_hand=inventory.quantity_on_hand,
        average_daily_sales=daily_demand.quantize(Decimal("0.01")),
        lead_time_days=lead_time,
        reorder_point=reorder_point,
        target_stock=target_stock,
        recommended_quantity=recommended,
        used_fallback_demand=used_fallback,
    )


def run_reorder_checks(session: Session, settings: Settings | None = None) -> list[ReorderDecision]:
    """Create/update open alerts for products at or below their reorder point.

    Product and inventory rows are locked during each decision to ensure a
    scheduled worker cannot race a stock-changing request and publish stale
    recommendations.
    """

    settings = settings or get_settings()
    decisions: list[ReorderDecision] = []
    with session.begin():
        products = list(session.scalars(select(Product).where(Product.is_active.is_(True)).order_by(Product.id).with_for_update()))
        for product in products:
            session.scalar(select(Inventory).where(Inventory.product_id == product.id).with_for_update())
            decision = evaluate_reorder_for_product(session, product.id, settings)
            if decision.on_hand > decision.reorder_point:
                alert = session.scalar(
                    select(ReorderAlert)
                    .where(ReorderAlert.product_id == product.id, ReorderAlert.status == AlertStatus.OPEN)
                    .with_for_update()
                )
                if alert is not None:
                    alert.status = AlertStatus.RESOLVED
                    alert.resolved_at = utc_now()
                continue
            alert = session.scalar(
                select(ReorderAlert)
                .where(ReorderAlert.product_id == product.id, ReorderAlert.status == AlertStatus.OPEN)
                .with_for_update()
            )
            if alert is None:
                alert = ReorderAlert(product_id=product.id)
                session.add(alert)
            alert.current_quantity = decision.on_hand
            alert.reorder_point = decision.reorder_point
            alert.recommended_order_quantity = decision.recommended_quantity
            alert.average_daily_sales = decision.average_daily_sales
            alert.used_fallback_demand = decision.used_fallback_demand
            decisions.append(decision)
    return decisions


def list_open_alerts(session: Session) -> list[ReorderAlert]:
    return list(
        session.scalars(
            select(ReorderAlert).where(ReorderAlert.status == AlertStatus.OPEN).order_by(ReorderAlert.created_at.desc())
        )
    )
