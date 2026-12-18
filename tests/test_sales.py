import pytest

from app.errors import InsufficientStockError
from app.schemas import SaleCreate, SaleLineCreate
from app.services import catalog, sales
from tests.conftest import create_product


def test_sale_is_atomic_and_idempotent(session):
    product = create_product(session, initial_quantity=10)
    payload = SaleCreate(idempotency_key="sale-transaction-001", lines=[SaleLineCreate(product_id=product.id, quantity=4)])

    first = sales.record_sale(session, payload)
    session.rollback()
    second = sales.record_sale(session, payload)
    session.rollback()

    assert second.id == first.id
    assert catalog.get_inventory(session, product.id).quantity_on_hand == 6


def test_insufficient_stock_rolls_back_whole_sale(session):
    first = create_product(session, sku="EGGS-001", initial_quantity=8)
    second = create_product(session, sku="BREAD-001", initial_quantity=2)
    with pytest.raises(InsufficientStockError):
        sales.record_sale(
            session,
            SaleCreate(
                idempotency_key="sale-insufficient-001",
                lines=[SaleLineCreate(product_id=first.id, quantity=3), SaleLineCreate(product_id=second.id, quantity=3)],
            ),
        )

    assert catalog.get_inventory(session, first.id).quantity_on_hand == 8
    assert catalog.get_inventory(session, second.id).quantity_on_hand == 2


def test_duplicate_sale_lines_are_rejected_by_input_schema(session):
    product = create_product(session)
    with pytest.raises(ValueError, match="must not repeat"):
        SaleCreate(
            idempotency_key="sale-duplicate-lines-001",
            lines=[SaleLineCreate(product_id=product.id, quantity=1), SaleLineCreate(product_id=product.id, quantity=1)],
        )
