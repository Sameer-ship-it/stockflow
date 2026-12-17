# High-Level Design

## Components

- **Streamlit operations console**: browser-facing application for catalog, sales, purchasing, imports, replenishment, reports, and exports. It calls the same service layer as FastAPI; it does not mutate tables directly.
- **FastAPI application**: exposes versioned operational REST APIs and OpenAPI documentation.
- **Service layer**: owns inventory mutation, sales, purchase receiving, reorder, reporting, and import rules.
- **SQLAlchemy persistence layer**: supports PostgreSQL in production and SQLite for isolated local tests.
- **PostgreSQL**: source of truth for products, inventory, sales, purchase orders, stock movements, alerts, and import batches.
- **AWS adapter layer**: wraps the FastAPI service with Mangum for API Gateway, runs scheduled reorder checks from EventBridge, and imports S3 objects using the ingestion service.

## Data consistency strategy

Mutating operations run inside database transactions. On PostgreSQL, the service selects relevant product and inventory records with `FOR UPDATE` before validating and changing quantities. This serializes conflicting stock changes. Each sale and receipt accepts a client idempotency key stored under a unique database constraint. Stock movements retain an audit record for every accepted change.

## Local and AWS modes

Local mode uses the default SQLite connection and runs through Streamlit for the operations console or directly through Uvicorn for REST API development. PostgreSQL can be started with Docker Compose. The AWS handlers require `STOCKFLOW_DATABASE_URL` to point to a reachable PostgreSQL database, but importing or running the local application does not require AWS credentials.
