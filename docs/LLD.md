# Low-Level Design

## Core tables

| Table | Responsibility |
| --- | --- |
| `suppliers` | Supplier identity and default lead time. |
| `products` | SKU, pricing, safety stock, and supplier linkage. |
| `inventory` | One row per product with `on_hand` quantity. |
| `sales` / `sale_lines` | Idempotent sale header and line items. |
| `purchase_orders` / `purchase_order_lines` | Supplier replenishment intent. |
| `purchase_receipts` / `purchase_receipt_lines` | Idempotent stock receiving records. |
| `stock_movements` | Immutable audit trail for every inventory delta. |
| `reorder_alerts` | Current and resolved replenishment recommendations. |
| `import_batches` / `import_rejections` | Source-digest, record counts, and rejected import records. |

## Transaction rules

### Sale

1. Lock the requested product and inventory records in deterministic product-ID order.
2. Return a prior sale if its idempotency key already exists.
3. Reject unknown, inactive, or insufficient-stock products before mutating inventory.
4. Insert sale, lines, and negative stock movements; decrement all inventory in the same transaction.

### Purchase-order receipt

1. Lock the purchase order, its lines, products, and inventory rows.
2. Return the existing receipt for a repeated receipt key.
3. Reject a new receipt after the order has been received.
4. Insert receipt, receipt lines, positive stock movements, and quantities in the same transaction.

### Import

1. Read CSV or JSON bytes and hash the source.
2. Return the existing batch if the same digest was already processed.
3. Validate shape, row fields, and duplicate SKUs; persist rejected records with reasons.
4. Lock known product/inventory rows and apply valid deltas with import-batch references in one transaction.

## Reorder rule

The engine sums completed sale-line quantities inside `sales_lookback_days` and divides by the lookback length. If fewer than `min_history_days` distinct sales days are present (or the total is zero), it uses `fallback_daily_demand`, marks the assessment as fallback-driven, and still evaluates the product against its safety stock. Supplier lead time overrides the product default when available.
