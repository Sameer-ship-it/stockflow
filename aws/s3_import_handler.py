"""S3 event target that applies uploaded inventory adjustments exactly once."""

from __future__ import annotations

from typing import Any
from urllib.parse import unquote_plus

import boto3

from app.core.logging import configure_logging, get_logger
from app.database import SessionLocal, create_schema
from app.services.imports import ingest_inventory_adjustments

logger = get_logger(__name__)


def handler(event: dict[str, Any], context: Any) -> dict[str, int]:
    """Fetch each S3 object and use its content hash as the idempotency key."""

    configure_logging()
    create_schema()
    client = boto3.client("s3")
    imported = 0
    for record in event.get("Records", []):
        s3 = record["s3"]
        bucket = s3["bucket"]["name"]
        key = unquote_plus(s3["object"]["key"])
        suffix = key.rsplit(".", 1)[-1].lower() if "." in key else ""
        if suffix not in {"csv", "json"}:
            logger.warning("skipping unsupported import object", extra={"bucket": bucket, "key": key})
            continue
        content = client.get_object(Bucket=bucket, Key=key)["Body"].read()
        with SessionLocal() as session:
            batch = ingest_inventory_adjustments(
                session,
                content=content,
                source_name=f"s3://{bucket}/{key}",
                source_format=suffix,
            )
        imported += 1
        logger.info("processed S3 import", extra={"batch_id": batch.id, "bucket": bucket, "key": key})
    return {"objects_processed": imported}
