"""Isolated SQLite database and reusable service fixtures."""

from collections.abc import Generator

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.schemas import ProductCreate, SupplierCreate
from app.services import catalog


@pytest.fixture()
def session_factory() -> Generator[sessionmaker[Session], None, None]:
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(dbapi_connection, _):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    try:
        yield factory
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


@pytest.fixture()
def session(session_factory: sessionmaker[Session]) -> Generator[Session, None, None]:
    db_session = session_factory()
    try:
        yield db_session
    finally:
        db_session.close()


def _finish_read_transaction(session: Session) -> None:
    """Make helpers composable with services that return ORM objects after a read."""

    if session.in_transaction():
        session.commit()


def create_supplier(session: Session, *, name: str = "Fresh Fields"):
    _finish_read_transaction(session)
    supplier = catalog.create_supplier(
        session,
        SupplierCreate(name=name, email="orders@example.test", default_lead_time_days=3),
    )
    _finish_read_transaction(session)
    return supplier


def create_product(
    session: Session,
    *,
    sku: str = "MILK-001",
    initial_quantity: int = 20,
    safety_stock: int = 5,
    supplier_id: int | None = None,
) -> object:
    _finish_read_transaction(session)
    product = catalog.create_product(
        session,
        ProductCreate(
            sku=sku,
            name=f"Product {sku}",
            category="dairy",
            unit_cost="20.00",
            selling_price="30.00",
            initial_quantity=initial_quantity,
            safety_stock=safety_stock,
            lead_time_days=3,
            supplier_id=supplier_id,
        ),
    )
    _finish_read_transaction(session)
    return product
