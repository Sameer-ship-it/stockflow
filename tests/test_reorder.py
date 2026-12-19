from datetime import datetime, timedelta, timezone

from app.services import reorder, sales
from app.schemas import SaleCreate, SaleLineCreate
from tests.conftest import create_product, create_supplier


def test_reorder_uses_sufficient_historical_sales_and_supplier_lead_time(session):
    supplier = create_supplier(session)
    product = create_product(session, sku="YOGURT-001", initial_quantity=20, safety_stock=12, supplier_id=supplier.id)
    product_id = product.id
    now = datetime.now(timezone.utc)
    for day in range(7):
        sales.record_sale(
            session,
            SaleCreate(
                idempotency_key=f"historic-yogurt-{day:02d}",
                occurred_at=now - timedelta(days=day + 1),
                lines=[SaleLineCreate(product_id=product_id, quantity=1)],
            ),
        )
        session.rollback()

    reorder.run_reorder_checks(session)
    session.rollback()
    alert = next(item for item in reorder.list_open_alerts(session) if item.product_id == product_id)
    assert alert.used_fallback_demand is False
    assert alert.reorder_point == 13
    assert alert.current_quantity == 13


def test_reorder_uses_documented_fallback_when_history_is_insufficient(session):
    product = create_product(session, sku="NEW-ITEM-001", initial_quantity=0, safety_stock=2)
    session.rollback()
    reorder.run_reorder_checks(session)
    session.rollback()
    alert = next(item for item in reorder.list_open_alerts(session) if item.product_id == product.id)
    assert alert.used_fallback_demand is True
    assert str(alert.average_daily_sales) == "1.000"
    assert alert.reorder_point == 5
