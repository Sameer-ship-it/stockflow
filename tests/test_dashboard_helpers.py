from decimal import Decimal

from ui.view_models import inventory_state, money, quantity_label


def test_dashboard_formats_operational_values():
    assert money(Decimal("1234.5")) == "$1,234.50"
    assert quantity_label(1250, "packets") == "1,250 packets"


def test_dashboard_inventory_health_states_are_explainable():
    assert inventory_state(0, 10) == "out of stock"
    assert inventory_state(10, 10) == "at safety stock"
    assert inventory_state(11, 10) == "healthy"
