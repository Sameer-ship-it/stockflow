"""Validated, auditable CSV/JSON inventory-adjustment ingestion."""

from __future__ import annotations

import csv
import hashlib
import io
import json
from collections.abc import Iterable
from dataclasses import dataclass

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.logging import get_logger
from app.errors import ConflictError
from app.models import ImportBatch, ImportRejection, ImportStatus, Inventory, Product, StockMovement, StockMovementType
from app.schemas import ImportRecord

logger = get_logger(__name__)


@dataclass(frozen=True)
class ParsedRecord:
    record_number: int
    raw: dict[str, object]
    value: ImportRecord


def _parse_payload(content: bytes, source_format: str) -> list[dict[str, object]]:
    try:
        decoded = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("import must be UTF-8 encoded") from exc
    if source_format == "csv":
        reader = csv.DictReader(io.StringIO(decoded))
        if not reader.fieldnames or not {"sku", "quantity_delta"}.issubset(reader.fieldnames):
            raise ValueError("CSV requires sku and quantity_delta columns")
        return [dict(row) for row in reader]
    if source_format == "json":
        try:
            raw = json.loads(decoded)
        except json.JSONDecodeError as exc:
            raise ValueError("JSON import is malformed") from exc
        if not isinstance(raw, list) or not all(isinstance(item, dict) for item in raw):
            raise ValueError("JSON import must be an array of records")
        return [dict(item) for item in raw]
    raise ValueError("only CSV and JSON imports are supported")


def _reason(error: ValidationError | ValueError | str) -> str:
    if isinstance(error, str):
        return error
    if isinstance(error, ValueError):
        return str(error)
    return "; ".join(item["msg"] for item in error.errors())[:500]


def ingest_inventory_adjustments(
    session: Session,
    *,
    content: bytes,
    source_name: str,
    source_format: str,
) -> ImportBatch:
    """Apply valid adjustment records once and persist all rejected records.

    The SHA-256 digest is a durable content idempotency key. Records within a
    batch may only mention an SKU once: duplicates are rejected, never applied
    twice. Product and inventory rows are locked in stable order before stock
    changes are made.
    """

    normalized_format = source_format.lower().removeprefix(".")
    records = _parse_payload(content, normalized_format)
    digest = hashlib.sha256(content).hexdigest()

    with session.begin():
        existing = session.scalar(
            select(ImportBatch)
            .options(selectinload(ImportBatch.rejections))
            .where(ImportBatch.source_sha256 == digest)
        )
        if existing is not None:
            logger.info("skipping duplicate import", extra={"batch_id": existing.id, "sha256": digest})
            return existing

        batch = ImportBatch(
            source_name=source_name,
            source_format=normalized_format,
            source_sha256=digest,
            status=ImportStatus.COMPLETED,
            received_records=len(records),
        )
        session.add(batch)
        session.flush()

        parsed: list[ParsedRecord] = []
        seen_skus: set[str] = set()
        for record_number, raw in enumerate(records, start=1):
            try:
                value = ImportRecord.model_validate(raw)
                if value.sku in seen_skus:
                    raise ValueError(f"duplicate SKU '{value.sku}' within this batch")
                seen_skus.add(value.sku)
                parsed.append(ParsedRecord(record_number, raw, value))
            except (ValidationError, ValueError) as exc:
                session.add(ImportRejection(batch_id=batch.id, record_number=record_number, reason=_reason(exc), raw_record=raw))

        skus = sorted({entry.value.sku for entry in parsed})
        products = list(
            session.scalars(select(Product).where(Product.sku.in_(skus)).order_by(Product.id).with_for_update())
        ) if skus else []
        products_by_sku = {product.sku: product for product in products}
        inventories = list(
            session.scalars(
                select(Inventory).where(Inventory.product_id.in_([product.id for product in products])).order_by(Inventory.product_id).with_for_update()
            )
        ) if products else []
        inventories_by_product = {inventory.product_id: inventory for inventory in inventories}

        accepted = 0
        rejected = len(records) - len(parsed)
        for entry in parsed:
            product = products_by_sku.get(entry.value.sku)
            inventory = inventories_by_product.get(product.id) if product else None
            issue: str | None = None
            if product is None:
                issue = f"unknown SKU '{entry.value.sku}'"
            elif not product.is_active:
                issue = f"inactive SKU '{entry.value.sku}'"
            elif inventory is None:
                issue = f"inventory row missing for SKU '{entry.value.sku}'"
            elif inventory.quantity_on_hand + entry.value.quantity_delta < 0:
                issue = f"adjustment would make SKU '{entry.value.sku}' inventory negative"
            if issue:
                session.add(ImportRejection(batch_id=batch.id, record_number=entry.record_number, reason=issue, raw_record=entry.raw))
                rejected += 1
                continue

            inventory.quantity_on_hand += entry.value.quantity_delta
            session.add(
                StockMovement(
                    product_id=product.id,
                    movement_type=StockMovementType.IMPORT,
                    quantity_delta=entry.value.quantity_delta,
                    reference_type="import",
                    reference_id=entry.value.reference_id or f"batch:{batch.id}:record:{entry.record_number}",
                    import_batch_id=batch.id,
                    note=entry.value.note,
                )
            )
            accepted += 1
        batch.accepted_records = accepted
        batch.rejected_records = rejected
        logger.info(
            "processed inventory import",
            extra={"batch_id": batch.id, "accepted": accepted, "rejected": rejected, "source": source_name},
        )
    return session.scalar(select(ImportBatch).options(selectinload(ImportBatch.rejections)).where(ImportBatch.id == batch.id))


def get_import_batch(session: Session, batch_id: int) -> ImportBatch | None:
    return session.scalar(select(ImportBatch).options(selectinload(ImportBatch.rejections)).where(ImportBatch.id == batch_id))
