"""HTTP API for StockFlow's local and Lambda-hosted deployments."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_session
from app.errors import DomainError, NotFoundError
from app.models import ImportBatch, Inventory, Product
from app.schemas import (
    ImportBatchResponse,
    InventoryAdjustment,
    InventoryReportItem,
    InventoryReportResponse,
    InventoryResponse,
    ProductCreate,
    ProductResponse,
    ProductUpdate,
    PurchaseOrderCreate,
    PurchaseOrderResponse,
    PurchaseReceiptCreate,
    PurchaseReceiptResponse,
    ReorderAlertResponse,
    ReorderRunResponse,
    SaleCreate,
    SaleResponse,
    SupplierCreate,
    SupplierResponse,
)
from app.services import catalog, imports, purchase_orders, reorder, reporting, sales
from app.security import require_api_token

router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_api_token)])


def _inventory_response(inventory: Inventory) -> InventoryResponse:
    return InventoryResponse(
        product_id=inventory.product_id,
        sku=inventory.product.sku,
        product_name=inventory.product.name,
        quantity_on_hand=inventory.quantity_on_hand,
        updated_at=inventory.updated_at,
    )


def _alert_response(session: Session, alert) -> ReorderAlertResponse:
    product = session.get(Product, alert.product_id)
    return ReorderAlertResponse(
        id=alert.id,
        product_id=alert.product_id,
        sku=product.sku,
        product_name=product.name,
        status=alert.status.value,
        average_daily_sales=alert.average_daily_sales,
        reorder_point=alert.reorder_point,
        recommended_order_quantity=alert.recommended_order_quantity,
        current_quantity=alert.current_quantity,
        used_fallback_demand=alert.used_fallback_demand,
        updated_at=alert.updated_at,
    )


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.post("/suppliers", response_model=SupplierResponse, status_code=status.HTTP_201_CREATED)
def create_supplier(payload: SupplierCreate, session: Session = Depends(get_session)):
    return catalog.create_supplier(session, payload)


@router.post("/products", response_model=ProductResponse, status_code=status.HTTP_201_CREATED)
def create_product(payload: ProductCreate, session: Session = Depends(get_session)):
    return catalog.create_product(session, payload)


@router.get("/products", response_model=list[ProductResponse])
def list_products(active_only: bool = False, session: Session = Depends(get_session)):
    return catalog.list_products(session, active_only=active_only)


@router.get("/products/{product_id}", response_model=ProductResponse)
def get_product(product_id: int, session: Session = Depends(get_session)):
    return catalog.get_product(session, product_id)


@router.patch("/products/{product_id}", response_model=ProductResponse)
def update_product(product_id: int, payload: ProductUpdate, session: Session = Depends(get_session)):
    return catalog.update_product(session, product_id, payload)


@router.get("/inventory/{product_id}", response_model=InventoryResponse)
def inventory(product_id: int, session: Session = Depends(get_session)):
    return _inventory_response(catalog.get_inventory(session, product_id))


@router.post("/inventory/{product_id}/adjustments", response_model=InventoryResponse)
def adjust_inventory(product_id: int, payload: InventoryAdjustment, session: Session = Depends(get_session)):
    return _inventory_response(catalog.adjust_inventory(session, product_id, payload))


@router.post("/sales", response_model=SaleResponse, status_code=status.HTTP_201_CREATED)
def create_sale(payload: SaleCreate, session: Session = Depends(get_session)):
    return sales.record_sale(session, payload)


@router.get("/sales/{sale_id}", response_model=SaleResponse)
def get_sale(sale_id: int, session: Session = Depends(get_session)):
    return sales.get_sale(session, sale_id)


@router.post("/purchase-orders", response_model=PurchaseOrderResponse, status_code=status.HTTP_201_CREATED)
def create_purchase_order(payload: PurchaseOrderCreate, session: Session = Depends(get_session)):
    return purchase_orders.create_purchase_order(session, payload)


@router.get("/purchase-orders/{purchase_order_id}", response_model=PurchaseOrderResponse)
def get_purchase_order(purchase_order_id: int, session: Session = Depends(get_session)):
    return purchase_orders.get_purchase_order(session, purchase_order_id)


@router.post("/purchase-orders/{purchase_order_id}/receive", response_model=PurchaseReceiptResponse)
def receive_purchase_order(
    purchase_order_id: int,
    payload: PurchaseReceiptCreate,
    session: Session = Depends(get_session),
):
    return purchase_orders.receive_purchase_order(session, purchase_order_id, payload)


@router.post("/replenishment/run", response_model=ReorderRunResponse)
def run_replenishment(session: Session = Depends(get_session)):
    active_count = session.scalar(select(func.count()).select_from(Product).where(Product.is_active.is_(True))) or 0
    previous_open = len(reorder.list_open_alerts(session))
    # Read queries start an implicit SQLAlchemy transaction; close it before
    # the service opens its explicit short write transaction.
    session.rollback()
    decisions = reorder.run_reorder_checks(session)
    current_open = len(reorder.list_open_alerts(session))
    return ReorderRunResponse(
        assessed_products=active_count,
        alerts_opened_or_updated=len(decisions),
        alerts_resolved=max(previous_open - current_open, 0),
    )


@router.get("/replenishment/alerts", response_model=list[ReorderAlertResponse])
def list_replenishment_alerts(session: Session = Depends(get_session)):
    return [_alert_response(session, alert) for alert in reorder.list_open_alerts(session)]


@router.get("/reports/inventory", response_model=InventoryReportResponse)
def get_inventory_report(session: Session = Depends(get_session)):
    items = [InventoryReportItem(**row.__dict__) for row in reporting.inventory_report(session)]
    return InventoryReportResponse(
        generated_at=datetime.now(timezone.utc),
        total_inventory_value=sum((item.inventory_value for item in items), Decimal("0")),
        items=items,
    )


@router.post("/imports/inventory", response_model=ImportBatchResponse, status_code=status.HTTP_201_CREATED)
async def import_inventory(
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
):
    source_format = Path(file.filename or "").suffix.lower().lstrip(".")
    if source_format not in {"csv", "json"}:
        raise HTTPException(status_code=422, detail="upload a .csv or .json inventory-adjustment file")
    content = await file.read()
    if not content:
        raise HTTPException(status_code=422, detail="import file is empty")
    try:
        return imports.ingest_inventory_adjustments(
            session,
            content=content,
            source_name=file.filename or "upload",
            source_format=source_format,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/imports/{batch_id}", response_model=ImportBatchResponse)
def get_import(batch_id: int, session: Session = Depends(get_session)):
    batch = imports.get_import_batch(session, batch_id)
    if batch is None:
        raise NotFoundError(f"import batch {batch_id} was not found")
    return batch


def domain_error_to_http(error: DomainError) -> HTTPException:
    code = 404 if isinstance(error, NotFoundError) else 409
    return HTTPException(status_code=code, detail=str(error))
