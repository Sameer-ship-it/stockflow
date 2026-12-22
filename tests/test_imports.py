import pytest

from app.services import catalog, imports
from tests.conftest import create_product


def test_csv_import_rejects_bad_rows_and_content_retry_does_not_double_add(session):
    product = create_product(session, sku="RICE-001", initial_quantity=10)
    content = (
        "sku,quantity_delta,reference_id,note\n"
        "RICE-001,5,restock-1,scheduled restock\n"
        "RICE-001,2,restock-2,duplicate row\n"
        "UNKNOWN-1,3,bad-sku,unknown product\n"
        "RICE-001,-99,too-low,invalid negative adjustment\n"
    ).encode()

    batch = imports.ingest_inventory_adjustments(session, content=content, source_name="adjustments.csv", source_format="csv")
    assert batch.accepted_records == 1
    assert batch.rejected_records == 3
    assert len(batch.rejections) == 3
    session.rollback()
    assert catalog.get_inventory(session, product.id).quantity_on_hand == 15
    session.rollback()

    retry = imports.ingest_inventory_adjustments(session, content=content, source_name="adjustments.csv", source_format="csv")
    assert retry.id == batch.id
    session.rollback()
    assert catalog.get_inventory(session, product.id).quantity_on_hand == 15


def test_invalid_json_import_is_rejected_before_any_stock_change(session):
    with pytest.raises(ValueError, match="malformed"):
        imports.ingest_inventory_adjustments(
            session, content=b"{not valid json", source_name="broken.json", source_format="json"
        )
