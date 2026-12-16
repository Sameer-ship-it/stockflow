"""Purchase-order and idempotent stock-receiving operations."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.errors import ConflictError, NotFoundError
from app.models import (
    Inventory,
    Product,
    PurchaseOrder,
    PurchaseOrderLine,
    PurchaseOrderStatus,
    PurchaseReceipt,
    PurchaseReceiptLine,
    StockMovement,
    StockMovementType,
    Supplier,
    utc_now,
)
from app.schemas import PurchaseOrderCreate, PurchaseReceiptCreate


def get_purchase_order(session: Session, purchase_order_id: int) -> PurchaseOrder:
    order = session.scalar(
        select(PurchaseOrder).options(selectinload(PurchaseOrder.lines)).where(PurchaseOrder.id == purchase_order_id)
    )
    if order is None:
        raise NotFoundError(f"purchase order {purchase_order_id} was not found")
    return order


def create_purchase_order(session: Session, payload: PurchaseOrderCreate) -> PurchaseOrder:
    """Create a supplier purchase order once for each client idempotency key."""

    product_ids = sorted(line.product_id for line in payload.lines)
    with session.begin():
        existing = session.scalar(
            select(PurchaseOrder)
            .options(selectinload(PurchaseOrder.lines))
            .where(PurchaseOrder.idempotency_key == payload.idempotency_key)
        )
        if existing is not None:
            return existing
        if session.scalar(select(PurchaseOrder).where(PurchaseOrder.order_number == payload.order_number)):
            raise ConflictError(f"purchase order number '{payload.order_number}' already exists")
        if not session.get(Supplier, payload.supplier_id):
            raise NotFoundError(f"supplier {payload.supplier_id} was not found")
        known_products = set(session.scalars(select(Product.id).where(Product.id.in_(product_ids))))
        missing = sorted(set(product_ids) - known_products)
        if missing:
            raise NotFoundError(f"products not found: {missing}")
        order = PurchaseOrder(
            order_number=payload.order_number,
            idempotency_key=payload.idempotency_key,
            supplier_id=payload.supplier_id,
        )
        session.add(order)
        session.flush()
        for line in payload.lines:
            session.add(
                PurchaseOrderLine(
                    purchase_order_id=order.id,
                    product_id=line.product_id,
                    quantity_ordered=line.quantity_ordered,
                )
            )
    return get_purchase_order(session, order.id)


def get_receipt(session: Session, receipt_id: int) -> PurchaseReceipt:
    receipt = session.scalar(
        select(PurchaseReceipt).options(selectinload(PurchaseReceipt.lines)).where(PurchaseReceipt.id == receipt_id)
    )
    if receipt is None:
        raise NotFoundError(f"purchase receipt {receipt_id} was not found")
    return receipt


def receive_purchase_order(session: Session, purchase_order_id: int, payload: PurchaseReceiptCreate) -> PurchaseReceipt:
    """Receive an open order exactly once and add its quantities atomically."""

    with session.begin():
        duplicate = session.scalar(
            select(PurchaseReceipt)
            .options(selectinload(PurchaseReceipt.lines))
            .where(PurchaseReceipt.idempotency_key == payload.idempotency_key)
        )
        if duplicate is not None:
            if duplicate.purchase_order_id != purchase_order_id:
                raise ConflictError("receipt idempotency key belongs to a different purchase order")
            return duplicate

        order = session.scalar(
            select(PurchaseOrder).where(PurchaseOrder.id == purchase_order_id).with_for_update()
        )
        if order is None:
            raise NotFoundError(f"purchase order {purchase_order_id} was not found")
        # A matching retry can have blocked behind this order lock. Recheck
        # after the wait before treating a received order as a conflict.
        duplicate = session.scalar(
            select(PurchaseReceipt)
            .options(selectinload(PurchaseReceipt.lines))
            .where(PurchaseReceipt.idempotency_key == payload.idempotency_key)
        )
        if duplicate is not None:
            if duplicate.purchase_order_id != purchase_order_id:
                raise ConflictError("receipt idempotency key belongs to a different purchase order")
            return duplicate
        if order.status != PurchaseOrderStatus.OPEN:
            raise ConflictError(f"purchase order {purchase_order_id} is already {order.status.value}")

        lines = list(
            session.scalars(
                select(PurchaseOrderLine)
                .where(PurchaseOrderLine.purchase_order_id == purchase_order_id)
                .order_by(PurchaseOrderLine.product_id)
                .with_for_update()
            )
        )
        product_ids = [line.product_id for line in lines]
        inventories = list(
            session.scalars(
                select(Inventory).where(Inventory.product_id.in_(product_ids)).order_by(Inventory.product_id).with_for_update()
            )
        )
        inventory_by_product = {inventory.product_id: inventory for inventory in inventories}
        missing_inventory = sorted(set(product_ids) - set(inventory_by_product))
        if missing_inventory:
            raise NotFoundError(f"inventory missing for products: {missing_inventory}")

        receipt = PurchaseReceipt(purchase_order_id=order.id, idempotency_key=payload.idempotency_key)
        session.add(receipt)
        session.flush()
        for line in lines:
            inventory = inventory_by_product[line.product_id]
            inventory.quantity_on_hand += line.quantity_ordered
            session.add(
                PurchaseReceiptLine(
                    purchase_receipt_id=receipt.id,
                    product_id=line.product_id,
                    quantity_received=line.quantity_ordered,
                )
            )
            session.add(
                StockMovement(
                    product_id=line.product_id,
                    movement_type=StockMovementType.RECEIPT,
                    quantity_delta=line.quantity_ordered,
                    reference_type="purchase_receipt",
                    reference_id=str(receipt.id),
                    note=f"received purchase order {order.order_number}",
                )
            )
        order.status = PurchaseOrderStatus.RECEIVED
        order.received_at = utc_now()
    return get_receipt(session, receipt.id)
