# API Reference

Start the service locally, then open `http://127.0.0.1:8000/docs` for the generated OpenAPI interface.

## Important write endpoints

| Operation | Endpoint | Safeguard |
| --- | --- | --- |
| Create a sale | `POST /api/v1/sales` | Required client idempotency key; row locks; all-or-nothing stock decrement. |
| Create a purchase order | `POST /api/v1/purchase-orders` | Required idempotency key and unique order number. |
| Receive a purchase order | `POST /api/v1/purchase-orders/{id}/receive` | Required idempotency key; locks order and inventory; one receipt per PO. |
| Adjust stock | `POST /api/v1/inventory/{id}/adjustments` | Locks inventory row; refuses a negative balance. |
| Run replenishment | `POST /api/v1/replenishment/run` | Uses lookback sales, lead time, safety stock and fallback demand. |
| Import adjustments | `POST /api/v1/imports/inventory` | Accepts `.csv`/`.json`; SHA-256 batch idempotency, rejected-row audit. |

## Example sale

```json
{
  "idempotency_key": "pos-store-12-transaction-8821",
  "lines": [{"product_id": 1, "quantity": 2}]
}
```

Retrying the identical client key returns the same sale rather than decrementing stock a second time.
