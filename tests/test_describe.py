"""Column descriptions (db/introspect.py), pinned for all 86 columns of §11.4.

The descriptions are what the retriever embeds with each column, what Gemma's
schema carries and what GET /schema shows. Every one of the 18 tables is pinned
here so a rule change shows exactly which descriptions it moves.

Before v6.1 the rules matched words anywhere in a column name, so "country"
and "discount_pct" (both containing "count") read "how many", and po_id read
"the po this purchase_order belongs to". The catalogue's own facts -- primary
key, foreign key -- now come first, and words are matched on the head noun.
"""

from __future__ import annotations

import pytest

from db.introspect import _describe
from scripts.seed_warehouse import FOREIGN_KEYS, TABLES

EXPECTED = """
    regions.region_id: identifier of a region
    regions.region_name: the name of the region
    categories.category_id: identifier of a category
    categories.name: the name of the category
    suppliers.supplier_id: identifier of a supplier
    suppliers.name: the name of the supplier
    suppliers.country: country of a supplier
    customers.customer_id: identifier of a customer
    customers.name: the name of the customer
    customers.region_id: the region this customer belongs to
    customers.created_at: the date the customer was created
    employees.employee_id: identifier of an employee
    employees.name: the name of the employee
    employees.title: the title of the employee
    employees.region_id: the region this employee belongs to
    employees.hired_on: the date the employee was hired
    products.product_id: identifier of a product
    products.sku: sku of a product
    products.name: the name of the product
    products.unit_cost: unit cost of a product, in money
    products.category_id: the category this product belongs to
    products.supplier_id: the supplier this product belongs to
    warehouses.warehouse_id: identifier of a warehouse
    warehouses.name: the name of the warehouse
    warehouses.city: city of a warehouse
    warehouses.region_id: the region this warehouse belongs to
    promotions.promotion_id: identifier of a promotion
    promotions.name: the name of the promotion
    promotions.starts_on: the date the promotion starts
    promotions.ends_on: the date the promotion ends
    promotions.discount_pct: discount of a promotion, as a percentage
    sales_targets.target_id: identifier of a sales target
    sales_targets.region_id: the region this sales target belongs to
    sales_targets.year: year of a sales target
    sales_targets.quarter: quarter of a sales target
    sales_targets.target_amount: target amount of a sales target, in money
    orders.order_id: identifier of an order
    orders.customer_id: the customer this order belongs to
    orders.order_date: the date of the order
    orders.amount: amount of an order, in money
    orders.employee_id: the employee this order belongs to
    order_items.order_item_id: identifier of an order item
    order_items.order_id: the order this order item belongs to
    order_items.product_id: the product this order item belongs to
    order_items.qty: how many, for an order item
    order_items.unit_price: unit price of an order item, in money
    shipments.shipment_id: identifier of a shipment
    shipments.order_id: the order this shipment belongs to
    shipments.shipped_on: the date the shipment was shipped
    shipments.carrier: carrier of a shipment
    shipments.units: how many, for a shipment
    shipments.warehouse_id: the warehouse this shipment belongs to
    returns.return_id: identifier of a return
    returns.order_id: the order this return belongs to
    returns.product_id: the product this return belongs to
    returns.returned_on: the date the return was returned
    returns.qty: how many, for a return
    returns.reason: reason of a return
    invoices.invoice_id: identifier of an invoice
    invoices.order_id: the order this invoice belongs to
    invoices.issued_on: the date the invoice was issued
    invoices.due_on: the date the invoice was due
    invoices.amount: amount of an invoice, in money
    invoices.status: status of an invoice
    payments.payment_id: identifier of a payment
    payments.invoice_id: the invoice this payment belongs to
    payments.paid_on: the date the payment was paid
    payments.amount: amount of a payment, in money
    payments.method: method of a payment
    inventory.inventory_id: identifier of an inventory
    inventory.warehouse_id: the warehouse this inventory belongs to
    inventory.product_id: the product this inventory belongs to
    inventory.on_hand: on hand of an inventory
    inventory.reorder_level: reorder level of an inventory
    inventory.counted_on: the date the inventory was counted
    purchase_orders.po_id: identifier of a purchase order
    purchase_orders.supplier_id: the supplier this purchase order belongs to
    purchase_orders.ordered_on: the date the purchase order was ordered
    purchase_orders.amount: amount of a purchase order, in money
    purchase_orders.status: status of a purchase order
    support_tickets.ticket_id: identifier of a support ticket
    support_tickets.customer_id: the customer this support ticket belongs to
    support_tickets.opened_on: the date the support ticket was opened
    support_tickets.closed_on: the date the support ticket was closed
    support_tickets.category: category of a support ticket
    support_tickets.priority: priority of a support ticket
"""


def _expected() -> dict[str, str]:
    pinned = {}
    for line in EXPECTED.strip().splitlines():
        column, description = line.strip().split(": ", 1)
        pinned[column] = description
    return pinned


def test_every_warehouse_column_is_described_as_pinned():
    references = {(t, c): f"public.{rt}.{rc}" for t, c, rt, rc in FOREIGN_KEYS}
    found = {
        f"{table}.{column}": _describe(table, column, is_key=(i == 0),
                                       references_to=references.get((table, column)))
        for table, columns in TABLES.items() for i, column in enumerate(columns)
    }
    assert len(found) == 86
    assert found == _expected()


@pytest.mark.parametrize(("table", "column", "kwargs", "wanted"), [
    # the catalogue beats the name
    ("purchase_orders", "po_id", {"is_key": True}, "identifier of a purchase order"),
    ("orders", "employee_id", {"references_to": "public.employees.employee_id"},
     "the employee this order belongs to"),
    # head noun, not substring
    ("suppliers", "country", {}, "country of a supplier"),
    ("customers", "phone_number", {}, "phone number of a customer"),
    ("orders", "total_units", {}, "how many, for an order"),
    ("orders", "unit_price", {}, "unit price of an order, in money"),
    ("promotions", "discount_pct", {}, "discount of a promotion, as a percentage"),
    # a or an by sound
    ("users", "user_id", {"is_key": True}, "identifier of a user"),
    ("hours", "hour_id", {"is_key": True}, "identifier of an hour"),
    # verbs
    ("promotions", "starts_on", {}, "the date the promotion starts"),
    ("employees", "hired_on", {}, "the date the employee was hired"),
    ("orders", "order_date", {}, "the date of the order"),
    # names and titles
    ("employees", "title", {}, "the title of the employee"),
    ("regions", "region_name", {}, "the name of the region"),
    # no constraint: the name is the fallback
    ("visits", "visit_id", {}, "identifier of a visit"),
    ("visits", "store_id", {}, "the store this visit belongs to"),
])
def test_the_rules(table, column, kwargs, wanted):
    assert _describe(table, column, **kwargs) == wanted
