"""StockFlow operations console.

Run locally with: ``streamlit run streamlit_app.py``.
"""

from __future__ import annotations

import json
from decimal import Decimal
from uuid import uuid4

import pandas as pd
import plotly.express as px
import streamlit as st

from app.core.config import get_settings
from app.errors import DomainError
from ui import data_access as data
from ui.view_models import money

st.set_page_config(page_title="StockFlow", page_icon="📦", layout="wide", initial_sidebar_state="expanded")
data.initialize_dashboard_database()


def _new_key(prefix: str) -> str:
    return f"{prefix}-{uuid4().hex[:20]}"


def _setup_state() -> None:
    defaults = {
        "sale_cart": [],
        "purchase_cart": [],
        "sale_key": _new_key("sale-ui"),
        "purchase_key": _new_key("po-ui"),
        "receipt_key": _new_key("receipt-ui"),
        "notice": None,
    }
    for key, value in defaults.items():
        st.session_state.setdefault(key, value)


def _flash(message: str) -> None:
    st.session_state.notice = message
    st.rerun()


def _show_notice() -> None:
    if notice := st.session_state.pop("notice", None):
        st.success(notice)


def _show_error(error: Exception) -> None:
    if isinstance(error, (DomainError, ValueError)):
        st.error(str(error))
    else:
        st.exception(error)


def _product_map() -> dict[int, dict]:
    return {product["id"]: product for product in data.active_product_options()}


def _cart_frame(cart: list[dict], products: dict[int, dict], quantity_field: str) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "SKU": products.get(row["product_id"], {}).get("sku", "Removed product"),
                "Product": products.get(row["product_id"], {}).get("name", "Removed product"),
                "Quantity": row[quantity_field],
            }
            for row in cart
        ]
    )


def _overview() -> None:
    st.title("Operations overview")
    st.caption("A live view of inventory, replenishment exposure, and same-day sales.")
    summary = data.dashboard_summary()
    metric_columns = st.columns(5)
    metric_columns[0].metric("Active products", f"{summary['product_count']:,}")
    metric_columns[1].metric("Units on hand", f"{summary['total_units']:,}")
    metric_columns[2].metric("Inventory value", money(summary["inventory_value"]))
    metric_columns[3].metric("Open replenishment alerts", f"{summary['open_alert_count']:,}")
    metric_columns[4].metric("Units sold today", f"{summary['sales_today_units']:,}")

    rows = data.inventory_rows()
    if not rows:
        st.info("Start by adding a supplier and product in Catalog & inventory.")
        return
    frame = pd.DataFrame(rows)
    left, right = st.columns((1.25, 1))
    with left:
        chart = px.bar(
            frame.groupby("Category", as_index=False)["Inventory value"].sum(),
            x="Category",
            y="Inventory value",
            color="Category",
            title="Inventory value by category",
            labels={"Inventory value": "Value (USD)"},
        )
        chart.update_layout(showlegend=False, margin=dict(l=0, r=0, t=48, b=0))
        st.plotly_chart(chart, use_container_width=True)
    with right:
        status = frame.groupby("Status", as_index=False).size().rename(columns={"size": "Products"})
        chart = px.pie(status, names="Status", values="Products", hole=0.55, title="Inventory health")
        chart.update_layout(margin=dict(l=0, r=0, t=48, b=0))
        st.plotly_chart(chart, use_container_width=True)
    st.subheader("Inventory needing attention")
    attention = frame[frame["Status"] != "healthy"]
    st.dataframe(attention if not attention.empty else frame.head(0), use_container_width=True, hide_index=True)


def _catalog_and_inventory() -> None:
    st.title("Catalog & inventory")
    st.caption("Maintain suppliers, products, and audited inventory adjustments.")
    supplier_tab, product_tab, adjustment_tab = st.tabs(["Suppliers", "Products", "Adjust inventory"])

    with supplier_tab:
        with st.form("new_supplier", clear_on_submit=True):
            name = st.text_input("Supplier name")
            email = st.text_input("Supplier email (optional)")
            lead_time = st.number_input("Default lead time (days)", min_value=0, max_value=365, value=3)
            submitted = st.form_submit_button("Add supplier", type="primary")
        if submitted:
            try:
                supplier = data.create_supplier(name=name, email=email, lead_time_days=int(lead_time))
                _flash(f"Supplier '{supplier['name']}' was added.")
            except Exception as exc:
                _show_error(exc)
        suppliers = data.supplier_options()
        if suppliers:
            st.dataframe(pd.DataFrame(suppliers)[["id", "name", "label"]], use_container_width=True, hide_index=True)
        else:
            st.info("No suppliers yet.")

    with product_tab:
        suppliers = data.supplier_options()
        supplier_ids = [None, *[supplier["id"] for supplier in suppliers]]
        supplier_labels = {None: "No supplier (use product lead time)"} | {
            supplier["id"]: supplier["label"] for supplier in suppliers
        }
        with st.form("new_product", clear_on_submit=True):
            left, right = st.columns(2)
            with left:
                sku = st.text_input("SKU", placeholder="MILK-001")
                name = st.text_input("Product name")
                category = st.text_input("Category", placeholder="Dairy")
                unit = st.text_input("Unit", value="each")
                initial_quantity = st.number_input("Initial on-hand quantity", min_value=0, value=0, step=1)
            with right:
                unit_cost = st.number_input("Unit cost (USD)", min_value=0.0, value=0.0, step=0.01, format="%.2f")
                selling_price = st.number_input("Selling price (USD)", min_value=0.0, value=0.0, step=0.01, format="%.2f")
                safety_stock = st.number_input("Safety stock", min_value=0, value=0, step=1)
                lead_time = st.number_input("Product lead time (days)", min_value=0, value=3, step=1)
                supplier_id = st.selectbox("Supplier", supplier_ids, format_func=lambda value: supplier_labels[value])
            submitted = st.form_submit_button("Create product", type="primary")
        if submitted:
            try:
                result = data.create_product(
                    sku=sku,
                    name=name,
                    category=category,
                    unit=unit,
                    unit_cost=Decimal(str(unit_cost)),
                    selling_price=Decimal(str(selling_price)),
                    safety_stock=int(safety_stock),
                    lead_time_days=int(lead_time),
                    supplier_id=supplier_id,
                    initial_quantity=int(initial_quantity),
                )
                _flash(f"Product {result['sku']} was created.")
            except Exception as exc:
                _show_error(exc)
        rows = data.inventory_rows()
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

    with adjustment_tab:
        products = _product_map()
        if not products:
            st.info("Create a product before adjusting inventory.")
            return
        ids = list(products)
        with st.form("inventory_adjustment", clear_on_submit=True):
            product_id = st.selectbox("Product", ids, format_func=lambda value: products[value]["label"])
            quantity_delta = st.number_input("Quantity change", min_value=-1_000_000, max_value=1_000_000, value=1, step=1)
            reason = st.text_input("Reason", placeholder="Cycle count correction")
            reference_id = st.text_input("Reference ID (optional)", placeholder="count-2026-12-10")
            submitted = st.form_submit_button("Apply audited adjustment", type="primary")
        if submitted:
            try:
                result = data.adjust_inventory(
                    product_id=product_id,
                    quantity_delta=int(quantity_delta),
                    reason=reason,
                    reference_id=reference_id,
                )
                _flash(f"Inventory adjusted. New on-hand quantity: {result['quantity_on_hand']:,}.")
            except Exception as exc:
                _show_error(exc)


def _sales() -> None:
    st.title("Sales processing")
    st.caption("Record a sale in one atomic transaction. Reusing an idempotency key is safe.")
    products = _product_map()
    if not products:
        st.info("Create active products before processing sales.")
        return
    ids = list(products)
    add_left, add_right, add_button = st.columns((3, 1, 1))
    selected_product = add_left.selectbox("Product to add", ids, format_func=lambda value: products[value]["label"], key="sale_product")
    quantity = add_right.number_input("Quantity", min_value=1, value=1, step=1, key="sale_quantity")
    if add_button.button("Add line", type="secondary", use_container_width=True):
        cart = st.session_state.sale_cart
        existing = next((line for line in cart if line["product_id"] == selected_product), None)
        if existing:
            existing["quantity"] += int(quantity)
        else:
            cart.append({"product_id": selected_product, "quantity": int(quantity)})
        st.rerun()
    st.subheader("Current sale")
    cart = st.session_state.sale_cart
    st.dataframe(_cart_frame(cart, products, "quantity"), use_container_width=True, hide_index=True)
    clear_column, _ = st.columns((1, 4))
    if clear_column.button("Clear sale"):
        st.session_state.sale_cart = []
        st.rerun()
    with st.form("confirm_sale"):
        key = st.text_input("Sale idempotency key", value=st.session_state.sale_key)
        submitted = st.form_submit_button("Record sale", type="primary", disabled=not cart)
    if submitted:
        try:
            result = data.record_sale(idempotency_key=key, lines=cart)
            st.session_state.sale_cart = []
            st.session_state.sale_key = _new_key("sale-ui")
            _flash(f"Sale #{result['id']} recorded with {result['line_count']} line(s).")
        except Exception as exc:
            _show_error(exc)


def _purchase_orders() -> None:
    st.title("Purchase orders")
    st.caption("Create supplier orders and receive each order exactly once.")
    suppliers = data.supplier_options()
    products = _product_map()
    if not suppliers or not products:
        st.info("Create at least one supplier and active product before creating a purchase order.")
        return
    supplier_by_id = {supplier["id"]: supplier for supplier in suppliers}
    product_ids = list(products)
    add_left, add_right, add_button = st.columns((3, 1, 1))
    selected_product = add_left.selectbox(
        "Product to order", product_ids, format_func=lambda value: products[value]["label"], key="po_product"
    )
    quantity = add_right.number_input("Order quantity", min_value=1, value=1, step=1, key="po_quantity")
    if add_button.button("Add line", type="secondary", use_container_width=True):
        cart = st.session_state.purchase_cart
        existing = next((line for line in cart if line["product_id"] == selected_product), None)
        if existing:
            existing["quantity_ordered"] += int(quantity)
        else:
            cart.append({"product_id": selected_product, "quantity_ordered": int(quantity)})
        st.rerun()
    st.subheader("New order")
    cart = st.session_state.purchase_cart
    st.dataframe(_cart_frame(cart, products, "quantity_ordered"), use_container_width=True, hide_index=True)
    with st.form("create_purchase_order"):
        order_number = st.text_input("Purchase order number", placeholder="PO-2026-0001")
        supplier_id = st.selectbox(
            "Supplier", list(supplier_by_id), format_func=lambda value: supplier_by_id[value]["label"]
        )
        idempotency_key = st.text_input("Order idempotency key", value=st.session_state.purchase_key)
        submitted = st.form_submit_button("Create purchase order", type="primary", disabled=not cart)
    if submitted:
        try:
            result = data.create_purchase_order(
                order_number=order_number,
                idempotency_key=idempotency_key,
                supplier_id=supplier_id,
                lines=cart,
            )
            st.session_state.purchase_cart = []
            st.session_state.purchase_key = _new_key("po-ui")
            _flash(f"Purchase order {result['order_number']} created.")
        except Exception as exc:
            _show_error(exc)
    if st.button("Clear order lines"):
        st.session_state.purchase_cart = []
        st.rerun()

    st.subheader("Open purchase orders")
    orders = data.open_purchase_orders()
    if not orders:
        st.info("There are no open purchase orders.")
        return
    st.dataframe(pd.DataFrame(orders).drop(columns=["id"]), use_container_width=True, hide_index=True)
    orders_by_id = {order["id"]: order for order in orders}
    with st.form("receive_purchase_order"):
        purchase_order_id = st.selectbox(
            "Order to receive",
            list(orders_by_id),
            format_func=lambda value: f"{orders_by_id[value]['Order']} — {orders_by_id[value]['Supplier']}",
        )
        receipt_key = st.text_input("Receipt idempotency key", value=st.session_state.receipt_key)
        submitted = st.form_submit_button("Receive full purchase order", type="primary")
    if submitted:
        try:
            result = data.receive_purchase_order(purchase_order_id=purchase_order_id, idempotency_key=receipt_key)
            st.session_state.receipt_key = _new_key("receipt-ui")
            _flash(f"Receipt #{result['id']} posted. Inventory was updated once.")
        except Exception as exc:
            _show_error(exc)


def _replenishment() -> None:
    st.title("Replenishment control")
    st.caption("Recommendations use supplier lead times, safety stock, and recent sales. Fallback demand is labelled clearly.")
    run_column, info_column = st.columns((1, 3))
    if run_column.button("Run stock check", type="primary", use_container_width=True):
        try:
            decisions = data.run_replenishment()
            _flash(f"Stock check completed. {len(decisions)} alert(s) opened or updated.")
        except Exception as exc:
            _show_error(exc)
    info_column.info(
        "Products need sales across the configured number of historic days before demand is treated as measured. "
        "New or sparse-history products use the documented fallback demand."
    )
    alerts = data.reorder_alert_rows()
    if not alerts:
        st.success("No open replenishment alerts. Run a stock check after adding products to create current recommendations.")
        return
    frame = pd.DataFrame(alerts)
    st.subheader("Open reorder alerts")
    st.dataframe(frame, use_container_width=True, hide_index=True)
    chart = px.bar(
        frame,
        x="SKU",
        y=["On hand", "Reorder point", "Suggested order"],
        barmode="group",
        title="On-hand stock against reorder exposure",
    )
    chart.update_layout(margin=dict(l=0, r=0, t=48, b=0), legend_title_text="")
    st.plotly_chart(chart, use_container_width=True)


def _imports() -> None:
    st.title("Inventory imports")
    st.caption("Upload a CSV or JSON adjustment file. Duplicate files are recognized by SHA-256 and are not applied twice.")
    uploaded = st.file_uploader("Adjustment file", type=["csv", "json"], help="Required fields: sku and quantity_delta.")
    if uploaded is not None:
        st.caption(f"Selected: {uploaded.name} · {uploaded.size:,} bytes")
        if st.button("Validate and process import", type="primary"):
            try:
                source_format = uploaded.name.rsplit(".", 1)[-1].lower()
                result = data.ingest_file(
                    content=uploaded.getvalue(), source_name=uploaded.name, source_format=source_format
                )
                st.session_state["latest_import"] = result
                _flash(
                    f"Import batch #{result['id']} processed: {result['accepted']} accepted, {result['rejected']} rejected."
                )
            except Exception as exc:
                _show_error(exc)
    if latest := st.session_state.get("latest_import"):
        st.subheader(f"Latest import: {latest['source_name']}")
        if latest["rejections"]:
            st.warning(f"{latest['rejected']} record(s) were rejected. Review and correct the source before uploading a revised file.")
            st.dataframe(pd.DataFrame(latest["rejections"]), use_container_width=True, hide_index=True)
        else:
            st.success("All rows in the latest import were accepted.")
    st.subheader("Recent import batches")
    st.dataframe(pd.DataFrame(data.recent_imports()), use_container_width=True, hide_index=True)
    with st.expander("Expected file structure"):
        st.code("sku,quantity_delta,reference_id,note\nMILK-001,12,delivery-101,verified delivery", language="csv")
        st.caption("Negative quantity changes are allowed only when the resulting stock level remains non-negative.")


def _reports() -> None:
    st.title("Inventory reporting")
    st.caption("Operational stock value and demand velocity calculated from the configured sales lookback period.")
    rows = data.inventory_report_rows()
    if not rows:
        st.info("Create products to generate inventory reporting.")
        return
    frame = pd.DataFrame(rows)
    total_value = frame["Inventory value"].sum()
    fast_movers = int((frame["Velocity"] == "fast").sum())
    no_sales = int((frame["Velocity"] == "no_sales").sum())
    metrics = st.columns(3)
    metrics[0].metric("Inventory value", money(total_value))
    metrics[1].metric("Fast-moving SKUs", fast_movers)
    metrics[2].metric("SKUs with no sales", no_sales)
    left, right = st.columns((1.4, 1))
    with left:
        chart = px.bar(frame.sort_values("Inventory value", ascending=False), x="SKU", y="Inventory value", color="Velocity", title="Inventory value by SKU")
        chart.update_layout(margin=dict(l=0, r=0, t=48, b=0))
        st.plotly_chart(chart, use_container_width=True)
    with right:
        chart = px.pie(frame, names="Velocity", title="Velocity distribution", hole=0.55)
        chart.update_layout(margin=dict(l=0, r=0, t=48, b=0))
        st.plotly_chart(chart, use_container_width=True)
    st.dataframe(frame, use_container_width=True, hide_index=True)
    csv = frame.to_csv(index=False).encode("utf-8")
    json_bytes = json.dumps(rows, default=str, indent=2).encode("utf-8")
    export_left, export_right = st.columns(2)
    export_left.download_button("Download CSV report", data=csv, file_name="stockflow-inventory-report.csv", mime="text/csv")
    export_right.download_button("Download JSON report", data=json_bytes, file_name="stockflow-inventory-report.json", mime="application/json")


def main() -> None:
    _setup_state()
    with st.sidebar:
        st.title("📦 StockFlow")
        st.caption("Inventory & replenishment control")
        page = st.radio(
            "Navigate",
            ["Overview", "Catalog & inventory", "Sales", "Purchase orders", "Replenishment", "Imports", "Reports"],
            label_visibility="collapsed",
        )
        st.divider()
        config = get_settings()
        st.caption(f"Environment: `{config.environment}`")
        st.caption("Database: local SQLite" if config.database_url.startswith("sqlite") else "Database: PostgreSQL")
        if st.button("Refresh dashboard", use_container_width=True):
            st.rerun()
    _show_notice()
    if page == "Overview":
        _overview()
    elif page == "Catalog & inventory":
        _catalog_and_inventory()
    elif page == "Sales":
        _sales()
    elif page == "Purchase orders":
        _purchase_orders()
    elif page == "Replenishment":
        _replenishment()
    elif page == "Imports":
        _imports()
    else:
        _reports()


if __name__ == "__main__":
    main()
