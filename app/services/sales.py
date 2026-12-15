"""Concurrency-safe and idempotent sales processing."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.errors import ConflictError, InsufficientStockError, NotFoundError
from app.models import Inventory, Product, Sale, SaleLine, StockMovement, StockMovementType
from app.schemas import SaleCreate


def get_sale(session: Session, sale_id: int) -> Sale:
    sale = session.scalar(select(Sale).options(selectinload(Sale.lines)).where(Sale.id == sale_id))
    if sale is None:
        raise NotFoundError(f"sale {sale_id} was not found")
    return sale


def record_sale(session: Session, payload: SaleCreate) -> Sale:
    """Create an all-or-nothing sale while safely decrementing inventory.

    PostgreSQL applies `FOR UPDATE` to product and inventory rows, serializing
    conflicting sales. The unique idempotency key makes retrying a request safe.
    """

    product_ids = sorted(line.product_id for line in payload.lines)
    try:
        with session.begin():
            existing = session.scalar(
                select(Sale)
                .options(selectinload(Sale.lines))
                .where(Sale.idempotency_key == payload.idempotency_key)
            )
            if existing is not None:
                return existing

            products = list(
                session.scalars(select(Product).where(Product.id.in_(product_ids)).order_by(Product.id).with_for_update())
            )
            product_by_id = {product.id: product for product in products}
            missing = sorted(set(product_ids) - set(product_by_id))
            if missing:
                raise NotFoundError(f"products not found: {missing}")
            inactive = [product.id for product in products if not product.is_active]
            if inactive:
                raise ConflictError(f"inactive products cannot be sold: {inactive}")

            inventories = list(
                session.scalars(
                    select(Inventory).where(Inventory.product_id.in_(product_ids)).order_by(Inventory.product_id).with_for_update()
                )
            )
            inventory_by_product = {inventory.product_id: inventory for inventory in inventories}
            missing_inventory = sorted(set(product_ids) - set(inventory_by_product))
            if missing_inventory:
                raise NotFoundError(f"inventory missing for products: {missing_inventory}")

            # A duplicate retry may have waited for the first request's row
            # locks. Recheck after locking so it returns the original sale.
            existing = session.scalar(
                select(Sale)
                .options(selectinload(Sale.lines))
                .where(Sale.idempotency_key == payload.idempotency_key)
            )
            if existing is not None:
                return existing

            for line in payload.lines:
                inventory = inventory_by_product[line.product_id]
                if inventory.quantity_on_hand < line.quantity:
                    product = product_by_id[line.product_id]
                    raise InsufficientStockError(
                        f"insufficient stock for SKU {product.sku}: requested {line.quantity}, "
                        f"available {inventory.quantity_on_hand}"
                    )

            sale = Sale(idempotency_key=payload.idempotency_key, occurred_at=payload.occurred_at)
            session.add(sale)
            session.flush()
            for line in payload.lines:
                product = product_by_id[line.product_id]
                inventory = inventory_by_product[line.product_id]
                inventory.quantity_on_hand -= line.quantity
                session.add(SaleLine(sale_id=sale.id, product_id=line.product_id, quantity=line.quantity, unit_price=product.selling_price))
                session.add(
                    StockMovement(
                        product_id=line.product_id,
                        movement_type=StockMovementType.SALE,
                        quantity_delta=-line.quantity,
                        reference_type="sale",
                        reference_id=str(sale.id),
                        note=f"sale idempotency key {payload.idempotency_key}",
                    )
                )
        return get_sale(session, sale.id)
    except IntegrityError:
        # The unique key is the final protection if two matching calls arrive
        # before either can observe the other's uncommitted sale.
        session.rollback()
        existing = session.scalar(
            select(Sale).options(selectinload(Sale.lines)).where(Sale.idempotency_key == payload.idempotency_key)
        )
        if existing is not None:
            return existing
        raise
