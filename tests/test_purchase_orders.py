import pytest

from app.errors import ConflictError
from app.schemas import PurchaseOrderCreate, PurchaseOrderLineCreate, PurchaseReceiptCreate
from app.services import catalog, purchase_orders
from tests.conftest import create_product, create_supplier


def test_receiving_purchase_order_is_idempotent_and_adds_stock_once(session):
    supplier = create_supplier(session)
    product = create_product(session, initial_quantity=10, supplier_id=supplier.id)
    order = purchase_orders.create_purchase_order(
        session,
        PurchaseOrderCreate(
            order_number="PO-1001",
            idempotency_key="purchase-order-1001",
            supplier_id=supplier.id,
            lines=[PurchaseOrderLineCreate(product_id=product.id, quantity_ordered=7)],
        ),
    )
    order_id = order.id
    product_id = product.id

    session.rollback()
    payload = PurchaseReceiptCreate(idempotency_key="receipt-po-1001")
    first = purchase_orders.receive_purchase_order(session, order_id, payload)
    session.rollback()
    retry = purchase_orders.receive_purchase_order(session, order_id, payload)
    session.rollback()

    assert first.id == retry.id
    assert catalog.get_inventory(session, product_id).quantity_on_hand == 17
    session.rollback()

    with pytest.raises(ConflictError):
        purchase_orders.receive_purchase_order(session, order_id, PurchaseReceiptCreate(idempotency_key="receipt-po-1001-alt"))
    assert catalog.get_inventory(session, product_id).quantity_on_hand == 17
