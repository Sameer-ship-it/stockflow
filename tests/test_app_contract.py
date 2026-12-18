from app.main import app


def test_application_exposes_required_local_api_contract():
    paths = set(app.openapi()["paths"])
    assert {
        "/api/v1/health",
        "/api/v1/sales",
        "/api/v1/purchase-orders",
        "/api/v1/replenishment/run",
        "/api/v1/imports/inventory",
        "/api/v1/reports/inventory",
    }.issubset(paths)
