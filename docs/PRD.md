# Product Requirements Document

## Problem

Grocery operations need a reliable way to record inventory movement, prevent overselling, identify products that need replenishment, receive purchase orders exactly once, and share operational reports.

## Goals

1. Manage suppliers, products, stock, sales, and purchase orders through a REST API.
2. Ensure that a sale changes inventory atomically and cannot be processed twice when clients retry requests.
3. Ensure that a purchase-order receipt cannot add the same stock twice.
4. Calculate replenishment needs from historical sales, supplier lead time, and safety stock.
5. Import stock adjustments from CSV/JSON with a complete audit trail of accepted and rejected records.
6. Support local execution with no cloud credentials and support AWS execution through Lambda handlers.
7. Provide a Streamlit operations console that calls the same transactional service layer as the REST API.

## Non-goals

- Real-time POS, supplier ERP, payment, or notification integration.
- Demand forecasting beyond a moving-average baseline.
- Deployment of paid cloud infrastructure from this project.

## Operations interface

The Streamlit console provides an overview dashboard; catalog and inventory controls; sales and purchase-order workflows; import rejection review; replenishment alerts; and downloadable reports. It preserves the same transaction, locking, and idempotency guarantees as the API by delegating all mutations to the application service layer.

## Acceptance criteria

| Requirement | Acceptance criterion |
| --- | --- |
| Concurrency | Inventory mutations execute in one transaction with product/inventory rows locked on PostgreSQL. |
| Sales | A sale either writes all sale lines and movements or writes nothing; an idempotency key returns the original sale. |
| Purchase receiving | A receipt idempotency key and received purchase-order state prevent duplicate stock additions. |
| Reorder engine | Uses sales lookback, lead time, safety stock, review period, and a stated fallback for insufficient history. |
| Imports | Parses CSV/JSON, validates rows, rejects duplicates/invalid rows, hashes sources, and records batch outcomes. |
| AWS path | Lambda handlers invoke the same services used locally for API, schedule, and S3 import events. |
| Tests | Tests cover success and failure paths for sales, receiving, reordering, and ingestion. |
