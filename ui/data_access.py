"""Dashboard read models and short-lived write adapters.

The Streamlit interface invokes the same application services as FastAPI. It
does not issue stock-changing SQL directly.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, TypeVar

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.database import SessionLocal, create_schema
from app.models import ImportBatch, Inventory, Product, PurchaseOrder, PurchaseOrderStatus, Sale, SaleLine, Supplier
from app.schemas import (
    InventoryAdjustment,
    ProductCreate,
    PurchaseOrderCreate,
    PurchaseReceiptCreate,
    SaleCreate,
    SaleLineCreate,
    SupplierCreate,
)
from app.services import catalog, imports, purchase_orders, reorder, reporting, sales
from ui.view_models import inventory_state

Result = TypeVar("Result")


def initialize_dashboard_database() -> None:
    """Create the local schema on first dashboard start."""

    create_schema()


@contextmanager
def session_scope():
    """Use a new session per screen operation to preserve service boundaries."""

    session = SessionLocal()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def _write(action: Callable[[Session], Result]) -> Result:
    """Run a service action in a fresh session, avoiding implicit read transactions."""

    with session_scope() as session:
        return action(session)


def dashboard_summary() -> dict[str, Any]:
    """Return a detached summary for the overview screen."""

    with session_scope() as session:
        inventory = list(session.execute(select(Product, Inventory).join(Inventory).order_by(Product.sku)))
        total_units = sum(record.quantity_on_hand for _, record in inventory)
        inventory_value = sum((product.unit_cost * record.quantity_on_hand for product, record in inventory), Decimal("0"))
        alerts = reorder.list_open_alerts(session)
        sales_today = session.scalar(
            select(func.coalesce(func.sum(SaleLine.quantity), 0))
            .join(Sale, Sale.id == SaleLine.sale_id)
            .where(Sale.occurred_at >= datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0))
        )
        return {
            "product_count": len(inventory),
            "total_units": int(total_units),
            "inventory_value": Decimal(inventory_value),
            "open_alert_count": len(alerts),
            "sales_today_units": int(sales_today or 0),
        }


def inventory_rows() -> list[dict[str, Any]]:
    with session_scope() as session:
        rows = session.execute(select(Product, Inventory).join(Inventory).order_by(Product.sku)).all()
        return [
            {
                "Product ID": product.id,
                "SKU": product.sku,
                "Product": product.name,
                "Category": product.category or "Uncategorised",
                "On hand": inventory.quantity_on_hand,
                "Unit": product.unit,
                "Safety stock": product.safety_stock,
                "Unit cost": float(product.unit_cost),
                "Inventory value": float(product.unit_cost * inventory.quantity_on_hand),
                "Status": inventory_state(inventory.quantity_on_hand, product.safety_stock),
                "Active": product.is_active,
            }
            for product, inventory in rows
        ]


def active_product_options() -> list[dict[str, Any]]:
    with session_scope() as session:
        rows = session.execute(
            select(Product, Inventory).join(Inventory).where(Product.is_active.is_(True)).order_by(Product.sku)
        ).all()
        return [
            {
                "id": product.id,
                "label": f"{product.sku} — {product.name} ({inventory.quantity_on_hand} {product.unit} on hand)",
                "sku": product.sku,
                "name": product.name,
                "on_hand": inventory.quantity_on_hand,
                "unit": product.unit,
            }
            for product, inventory in rows
        ]


def supplier_options() -> list[dict[str, Any]]:
    with session_scope() as session:
        suppliers = list(session.scalars(select(Supplier).order_by(Supplier.name)))
        return [
            {
                "id": supplier.id,
                "label": f"{supplier.name} ({supplier.default_lead_time_days}-day lead time)",
                "name": supplier.name,
            }
            for supplier in suppliers
        ]


def create_supplier(*, name: str, email: str | None, lead_time_days: int) -> dict[str, Any]:
    supplier = _write(
        lambda session: catalog.create_supplier(
            session,
            SupplierCreate(name=name, email=email or None, default_lead_time_days=lead_time_days),
        )
    )
    return {"id": supplier.id, "name": supplier.name}


def create_product(
    *,
    sku: str,
    name: str,
    category: str | None,
    unit: str,
    unit_cost: Decimal,
    selling_price: Decimal,
    safety_stock: int,
    lead_time_days: int,
    supplier_id: int | None,
    initial_quantity: int,
) -> dict[str, Any]:
    product = _write(
        lambda session: catalog.create_product(
            session,
            ProductCreate(
                sku=sku,
                name=name,
                category=category or None,
                unit=unit,
                unit_cost=unit_cost,
                selling_price=selling_price,
                safety_stock=safety_stock,
                lead_time_days=lead_time_days,
                supplier_id=supplier_id,
                initial_quantity=initial_quantity,
            ),
        )
    )
    return {"id": product.id, "sku": product.sku}


def adjust_inventory(*, product_id: int, quantity_delta: int, reason: str, reference_id: str | None) -> dict[str, Any]:
    inventory = _write(
        lambda session: catalog.adjust_inventory(
            session,
            product_id,
            InventoryAdjustment(quantity_delta=quantity_delta, reason=reason, reference_id=reference_id or None),
        )
    )
    return {"product_id": inventory.product_id, "quantity_on_hand": inventory.quantity_on_hand}


def record_sale(*, idempotency_key: str, lines: list[dict[str, int]]) -> dict[str, Any]:
    sale = _write(
        lambda session: sales.record_sale(
            session,
            SaleCreate(
                idempotency_key=idempotency_key,
                lines=[SaleLineCreate(product_id=line["product_id"], quantity=line["quantity"]) for line in lines],
            ),
        )
    )
    return {"id": sale.id, "line_count": len(sale.lines)}


def create_purchase_order(
    *, order_number: str, idempotency_key: str, supplier_id: int, lines: list[dict[str, int]]
) -> dict[str, Any]:
    order = _write(
        lambda session: purchase_orders.create_purchase_order(
            session,
            PurchaseOrderCreate(
                order_number=order_number,
                idempotency_key=idempotency_key,
                supplier_id=supplier_id,
                lines=[
                    {"product_id": line["product_id"], "quantity_ordered": line["quantity_ordered"]}
                    for line in lines
                ],
            ),
        )
    )
    return {"id": order.id, "order_number": order.order_number}


def open_purchase_orders() -> list[dict[str, Any]]:
    with session_scope() as session:
        orders = list(
            session.scalars(
                select(PurchaseOrder)
                .options(selectinload(PurchaseOrder.lines), selectinload(PurchaseOrder.supplier))
                .where(PurchaseOrder.status == PurchaseOrderStatus.OPEN)
                .order_by(PurchaseOrder.created_at.desc())
            )
        )
        return [
            {
                "id": order.id,
                "Order": order.order_number,
                "Supplier": order.supplier.name,
                "Lines": len(order.lines),
                "Units ordered": sum(line.quantity_ordered for line in order.lines),
                "Created": order.created_at.strftime("%Y-%m-%d %H:%M UTC"),
            }
            for order in orders
        ]


def receive_purchase_order(*, purchase_order_id: int, idempotency_key: str) -> dict[str, Any]:
    receipt = _write(
        lambda session: purchase_orders.receive_purchase_order(
            session, purchase_order_id, PurchaseReceiptCreate(idempotency_key=idempotency_key)
        )
    )
    return {"id": receipt.id, "purchase_order_id": receipt.purchase_order_id}


def run_replenishment() -> list[dict[str, Any]]:
    decisions = _write(reorder.run_reorder_checks)
    return [
        {
            "SKU": decision.sku,
            "On hand": decision.on_hand,
            "Average daily sales": float(decision.average_daily_sales),
            "Lead time (days)": decision.lead_time_days,
            "Reorder point": decision.reorder_point,
            "Suggested order": decision.recommended_quantity,
            "Fallback demand": decision.used_fallback_demand,
        }
        for decision in decisions
    ]


def reorder_alert_rows() -> list[dict[str, Any]]:
    with session_scope() as session:
        alerts = reorder.list_open_alerts(session)
        product_ids = [alert.product_id for alert in alerts]
        products = {
            product.id: product
            for product in session.scalars(select(Product).where(Product.id.in_(product_ids)))
        } if product_ids else {}
        return [
            {
                "SKU": products[alert.product_id].sku,
                "Product": products[alert.product_id].name,
                "On hand": alert.current_quantity,
                "Average daily sales": float(alert.average_daily_sales),
                "Reorder point": alert.reorder_point,
                "Suggested order": alert.recommended_order_quantity,
                "Demand basis": "Fallback" if alert.used_fallback_demand else "Historical",
                "Updated": alert.updated_at.strftime("%Y-%m-%d %H:%M UTC"),
            }
            for alert in alerts
        ]


def ingest_file(*, content: bytes, source_name: str, source_format: str) -> dict[str, Any]:
    batch = _write(
        lambda session: imports.ingest_inventory_adjustments(
            session, content=content, source_name=source_name, source_format=source_format
        )
    )
    return {
        "id": batch.id,
        "source_name": batch.source_name,
        "accepted": batch.accepted_records,
        "rejected": batch.rejected_records,
        "rejections": [
            {"Record": rejection.record_number, "Reason": rejection.reason, "Raw record": rejection.raw_record}
            for rejection in batch.rejections
        ],
    }


def recent_imports() -> list[dict[str, Any]]:
    with session_scope() as session:
        batches = list(session.scalars(select(ImportBatch).order_by(ImportBatch.created_at.desc()).limit(10)))
        return [
            {
                "Batch": batch.id,
                "Source": batch.source_name,
                "Format": batch.source_format.upper(),
                "Received": batch.received_records,
                "Accepted": batch.accepted_records,
                "Rejected": batch.rejected_records,
                "Created": batch.created_at.strftime("%Y-%m-%d %H:%M UTC"),
            }
            for batch in batches
        ]


def inventory_report_rows() -> list[dict[str, Any]]:
    with session_scope() as session:
        rows = reporting.inventory_report(session)
        return [
            {
                "SKU": row.sku,
                "Product": row.product_name,
                "On hand": row.quantity_on_hand,
                "Unit cost": float(row.unit_cost),
                "Inventory value": float(row.inventory_value),
                "Average daily sales": float(row.average_daily_sales),
                "Stock cover days": float(row.stock_cover_days) if row.stock_cover_days is not None else None,
                "Velocity": row.velocity_classification,
            }
            for row in rows
        ]
