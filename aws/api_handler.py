"""API Gateway v2-compatible Lambda adapter for the actual FastAPI app."""

from mangum import Mangum

from app.main import app

handler = Mangum(app, lifespan="auto")
