"""Pydantic request and response schemas for the REST API."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class APIModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class SupplierCreate(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    email: str | None = Field(default=None, max_length=254)
    default_lead_time_days: int = Field(default=3, ge=0, le=365)


class SupplierResponse(APIModel):
    id: int
    name: str
    email: str | None
    default_lead_time_days: int
    created_at: datetime


class ProductCreate(BaseModel):
    sku: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=200)
    category: str | None = Field(default=None, max_length=120)
    unit: str = Field(default="each", min_length=1, max_length=32)
    unit_cost: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    selling_price: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    safety_stock: int = Field(default=0, ge=0)
    lead_time_days: int = Field(default=3, ge=0, le=365)
    supplier_id: int | None = None
    initial_quantity: int = Field(default=0, ge=0)

    @field_validator("sku")
    @classmethod
    def normalize_sku(cls, value: str) -> str:
        normalized = value.strip().upper()
        if not normalized:
            raise ValueError("sku cannot be blank")
        return normalized


class ProductUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    category: str | None = Field(default=None, max_length=120)
    unit_cost: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    selling_price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    safety_stock: int | None = Field(default=None, ge=0)
    lead_time_days: int | None = Field(default=None, ge=0, le=365)
    supplier_id: int | None = None
    is_active: bool | None = None


class ProductResponse(APIModel):
    id: int
    sku: str
    name: str
    category: str | None
    unit: str
    unit_cost: Decimal
    selling_price: Decimal
    safety_stock: int
    lead_time_days: int
    supplier_id: int | None
    is_active: bool
    created_at: datetime
    updated_at: datetime


class InventoryResponse(APIModel):
    product_id: int
    sku: str
    product_name: str
    quantity_on_hand: int
    updated_at: datetime


class InventoryAdjustment(BaseModel):
    quantity_delta: int = Field(ge=-1_000_000, le=1_000_000)
    reason: str = Field(min_length=3, max_length=300)
    reference_id: str | None = Field(default=None, max_length=128)

    @field_validator("quantity_delta")
    @classmethod
    def require_nonzero_delta(cls, value: int) -> int:
        if value == 0:
            raise ValueError("quantity_delta must not be zero")
        return value


class SaleLineCreate(BaseModel):
    product_id: int = Field(gt=0)
    quantity: int = Field(gt=0, le=1_000_000)


class SaleCreate(BaseModel):
    idempotency_key: str = Field(min_length=8, max_length=128)
    occurred_at: datetime = Field(default_factory=utc_now)
    lines: list[SaleLineCreate] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def require_unique_products(self) -> SaleCreate:
        product_ids = [line.product_id for line in self.lines]
        if len(product_ids) != len(set(product_ids)):
            raise ValueError("sale lines must not repeat the same product")
        return self


class SaleLineResponse(APIModel):
    product_id: int
    quantity: int
    unit_price: Decimal


class SaleResponse(APIModel):
    id: int
    idempotency_key: str
    occurred_at: datetime
    created_at: datetime
    lines: list[SaleLineResponse]


class PurchaseOrderLineCreate(BaseModel):
    product_id: int = Field(gt=0)
    quantity_ordered: int = Field(gt=0, le=1_000_000)


class PurchaseOrderCreate(BaseModel):
    order_number: str = Field(min_length=3, max_length=64)
    idempotency_key: str = Field(min_length=8, max_length=128)
    supplier_id: int = Field(gt=0)
    lines: list[PurchaseOrderLineCreate] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def require_unique_products(self) -> PurchaseOrderCreate:
        product_ids = [line.product_id for line in self.lines]
        if len(product_ids) != len(set(product_ids)):
            raise ValueError("purchase-order lines must not repeat the same product")
        return self


class PurchaseOrderLineResponse(APIModel):
    product_id: int
    quantity_ordered: int


class PurchaseOrderResponse(APIModel):
    id: int
    order_number: str
    idempotency_key: str
    supplier_id: int
    status: str
    created_at: datetime
    received_at: datetime | None
    lines: list[PurchaseOrderLineResponse]


class PurchaseReceiptCreate(BaseModel):
    idempotency_key: str = Field(min_length=8, max_length=128)


class PurchaseReceiptLineResponse(APIModel):
    product_id: int
    quantity_received: int


class PurchaseReceiptResponse(APIModel):
    id: int
    purchase_order_id: int
    idempotency_key: str
    received_at: datetime
    lines: list[PurchaseReceiptLineResponse]


class ReorderAlertResponse(APIModel):
    id: int
    product_id: int
    sku: str
    product_name: str
    status: str
    average_daily_sales: Decimal
    reorder_point: int
    recommended_order_quantity: int
    current_quantity: int
    used_fallback_demand: bool
    updated_at: datetime


class ReorderRunResponse(BaseModel):
    assessed_products: int
    alerts_opened_or_updated: int
    alerts_resolved: int


class InventoryReportItem(BaseModel):
    product_id: int
    sku: str
    product_name: str
    quantity_on_hand: int
    unit_cost: Decimal
    inventory_value: Decimal
    average_daily_sales: Decimal
    stock_cover_days: Decimal | None
    velocity_classification: Literal["fast", "slow", "no_sales"]


class InventoryReportResponse(BaseModel):
    generated_at: datetime
    total_inventory_value: Decimal
    items: list[InventoryReportItem]


class ImportRejectionResponse(APIModel):
    record_number: int
    reason: str
    raw_record: dict[str, object]


class ImportBatchResponse(APIModel):
    id: int
    source_name: str
    source_format: str
    source_sha256: str
    status: str
    received_records: int
    accepted_records: int
    rejected_records: int
    created_at: datetime
    rejections: list[ImportRejectionResponse] = []


class ImportRecord(BaseModel):
    sku: str = Field(min_length=2, max_length=64)
    quantity_delta: int = Field(ge=-1_000_000, le=1_000_000)
    reference_id: str | None = Field(default=None, max_length=128)
    note: str | None = Field(default=None, max_length=300)

    @field_validator("sku")
    @classmethod
    def normalize_sku(cls, value: str) -> str:
        normalized = value.strip().upper()
        if not normalized:
            raise ValueError("sku cannot be blank")
        return normalized

    @field_validator("quantity_delta")
    @classmethod
    def require_nonzero_delta(cls, value: int) -> int:
        if value == 0:
            raise ValueError("quantity_delta must not be zero")
        return value
