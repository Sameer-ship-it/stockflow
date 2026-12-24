"""EventBridge schedule target for the live reorder engine."""

from __future__ import annotations

from typing import Any

from app.core.logging import configure_logging, get_logger
from app.database import SessionLocal, create_schema
from app.services.reorder import run_reorder_checks

logger = get_logger(__name__)


def handler(event: dict[str, Any], context: Any) -> dict[str, int]:
    """Run the same transaction-backed calculation used by the local API."""

    configure_logging()
    create_schema()
    with SessionLocal() as session:
        decisions = run_reorder_checks(session)
    logger.info("completed scheduled reorder check", extra={"alerts": len(decisions), "event_id": event.get("id")})
    return {"alerts_opened_or_updated": len(decisions)}
