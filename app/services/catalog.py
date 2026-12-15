"""Supplier, product, and explicit inventory-adjustment operations."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import ConflictError, NotFoundError
from app.models import Inventory, Product, StockMovement, StockMovementType, Supplier
from app.schemas import InventoryAdjustment, ProductCreate, ProductUpdate, SupplierCreate


def create_supplier(session: Session, payload: SupplierCreate) -> Supplier:
    """Create a supplier, rejecting duplicate names."""

    with session.begin():
        if session.scalar(select(Supplier).where(Supplier.name == payload.name)):
            raise ConflictError(f"supplier '{payload.name}' already exists")
        supplier = Supplier(**payload.model_dump())
        session.add(supplier)
    session.refresh(supplier)
    return supplier


def create_product(session: Session, payload: ProductCreate) -> Product:
    """Create a product and its one-to-one inventory row atomically."""

    values = payload.model_dump()
    initial_quantity = values.pop("initial_quantity")
    with session.begin():
        if session.scalar(select(Product).where(Product.sku == payload.sku)):
            raise ConflictError(f"product SKU '{payload.sku}' already exists")
        if payload.supplier_id and not session.get(Supplier, payload.supplier_id):
            raise NotFoundError(f"supplier {payload.supplier_id} was not found")
        product = Product(**values)
        session.add(product)
        session.flush()
        inventory = Inventory(product_id=product.id, quantity_on_hand=initial_quantity)
        session.add(inventory)
        if initial_quantity:
            session.add(
                StockMovement(
                    product_id=product.id,
                    movement_type=StockMovementType.ADJUSTMENT,
                    quantity_delta=initial_quantity,
                    reference_type="product_create",
                    reference_id=str(product.id),
                    note="initial stock",
                )
            )
    session.refresh(product)
    return product


def list_products(session: Session, *, active_only: bool = False) -> list[Product]:
    """List product catalog entries."""

    statement = select(Product).order_by(Product.sku)
    if active_only:
        statement = statement.where(Product.is_active.is_(True))
    return list(session.scalars(statement))


def get_product(session: Session, product_id: int) -> Product:
    product = session.get(Product, product_id)
    if product is None:
        raise NotFoundError(f"product {product_id} was not found")
    return product


def update_product(session: Session, product_id: int, payload: ProductUpdate) -> Product:
    """Update mutable product settings with supplier existence checks."""

    changes = payload.model_dump(exclude_unset=True)
    with session.begin():
        product = session.scalar(select(Product).where(Product.id == product_id).with_for_update())
        if product is None:
            raise NotFoundError(f"product {product_id} was not found")
        if "supplier_id" in changes and changes["supplier_id"] is not None:
            if not session.get(Supplier, changes["supplier_id"]):
                raise NotFoundError(f"supplier {changes['supplier_id']} was not found")
        for key, value in changes.items():
            setattr(product, key, value)
    session.refresh(product)
    return product


def get_inventory(session: Session, product_id: int) -> Inventory:
    inventory = session.scalar(select(Inventory).where(Inventory.product_id == product_id))
    if inventory is None:
        raise NotFoundError(f"inventory for product {product_id} was not found")
    return inventory


def adjust_inventory(session: Session, product_id: int, payload: InventoryAdjustment) -> Inventory:
    """Apply a manually requested stock delta without allowing negative stock."""

    with session.begin():
        inventory = session.scalar(
            select(Inventory).where(Inventory.product_id == product_id).with_for_update()
        )
        if inventory is None:
            raise NotFoundError(f"inventory for product {product_id} was not found")
        new_quantity = inventory.quantity_on_hand + payload.quantity_delta
        if new_quantity < 0:
            raise ConflictError("inventory adjustment would make quantity_on_hand negative")
        inventory.quantity_on_hand = new_quantity
        session.add(
            StockMovement(
                product_id=product_id,
                movement_type=StockMovementType.ADJUSTMENT,
                quantity_delta=payload.quantity_delta,
                reference_type="manual_adjustment",
                reference_id=payload.reference_id or "manual",
                note=payload.reason,
            )
        )
    session.refresh(inventory)
    return inventory
