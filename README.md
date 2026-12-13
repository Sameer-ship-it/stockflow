# StockFlow

StockFlow is a production-style grocery inventory and replenishment application. It provides a Streamlit operations console and REST APIs for suppliers, products, stock adjustments, sales, purchase orders, inventory imports, reorder alerts, and daily inventory reporting.

The system is designed to run locally without cloud credentials. PostgreSQL is the production database target; SQLite is supported for local development and the automated tests.

## What StockFlow demonstrates

- Transactional, idempotent sales and purchase-order receiving.
- PostgreSQL row-level locking (`SELECT ... FOR UPDATE`) around inventory mutations.
- Reorder recommendations driven by a configurable moving average of historical sales, supplier lead time, safety stock, and review period.
- Validated CSV and JSON inventory imports with content hashing, duplicate detection, per-record rejections, and import-batch audit logs.
- API-ready AWS Lambda handlers for API Gateway, EventBridge reorder checks, and S3 import events, plus SAM deployment infrastructure.
- Structured logs, domain exceptions, health checks, tests for happy paths and failure scenarios, and GitHub Actions CI.
- A Streamlit frontend for inventory operations, sales, purchase receiving, imports, replenishment, reporting, and CSV/JSON report downloads.

## Architecture

```text
POS / Admin client
        |
        v
Streamlit operations console
        |
        +-- application service layer -- PostgreSQL
        |
FastAPI REST API  <--- API Gateway + Lambda handler (AWS path)
        |
        +-- transactional services -- PostgreSQL
        |       |                         |
        |       |                         +-- products, inventory, sales, POs,
        |       |                             movements, alerts, import audit logs
        |       +-- reorder engine
        |
        +-- EventBridge Lambda (scheduled reorder check)
        +-- S3 Lambda (validated CSV/JSON inventory imports)
        +-- CloudWatch structured logs
```

See [PRD](docs/PRD.md), [HLD](docs/HLD.md), and [LLD](docs/LLD.md) for aligned requirements and design decisions.

## Quick start

Prerequisites: Python 3.11+ is recommended. PostgreSQL is optional for local exploration because the default configuration uses a local SQLite database.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
Copy-Item .env.example .env
uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000/docs` for the interactive API.

Run the complete local application (dashboard plus the same transactional service layer):

```powershell
.\.venv\Scripts\Activate.ps1
streamlit run streamlit_app.py
```

Open `http://localhost:8501`. The dashboard works with the default SQLite database and needs no AWS credentials. Use PostgreSQL for multi-user production deployments.

Run the test suite:

```powershell
.\.venv\Scripts\python.exe -m pytest
```

Run with local PostgreSQL through Docker Compose:

```powershell
docker compose up -d postgres
$env:STOCKFLOW_DATABASE_URL = "postgresql+psycopg://stockflow:stockflow@localhost:5432/stockflow"
uvicorn app.main:app --reload
```

## Example workflow

1. `POST /api/v1/suppliers`
2. `POST /api/v1/products` with initial inventory
3. `POST /api/v1/sales` using a unique `idempotency_key`
4. `POST /api/v1/replenishment/run` to calculate and record alerts
5. `POST /api/v1/purchase-orders`, followed by `POST /api/v1/purchase-orders/{id}/receive`
6. `GET /api/v1/reports/inventory`

Inventory imports use `POST /api/v1/imports/inventory` with a CSV or JSON file. A repeated source file is recognized from its SHA-256 digest and is not applied twice.

## Reorder model

The reorder point uses a moving average of completed historical sales:

```text
reorder_point = ceil(average_daily_sales * supplier_lead_time_days + safety_stock)
target_stock = ceil(average_daily_sales * (supplier_lead_time_days + review_period_days) + safety_stock)
recommended_order_quantity = max(target_stock - on_hand, 0)
```

When fewer than `STOCKFLOW_MIN_HISTORY_DAYS` distinct sales days exist in the configured lookback window, StockFlow uses a conservative configured fallback daily demand rather than implying a reliable statistical forecast. Every alert records whether fallback demand was used.

## AWS implementation path

`aws/template.yaml` defines Lambda functions connected to API Gateway and an EventBridge schedule. `aws/s3_import_handler.py` is a functional handler for an S3 object-created event. These handlers call the same application service layer as the REST API. Deploying them requires an accessible PostgreSQL instance and configuration described in [AWS deployment notes](docs/AWS_DEPLOYMENT.md).

No cloud resources are created by this repository or by local startup.

## Important limits

This is a portfolio implementation. It does not integrate with a real POS, supplier ERP, notification service, payment system, or AWS account by default. Production deployments should run Alembic migrations, use a managed secrets store for the database URL, configure VPC networking, and set operational alert policies.
