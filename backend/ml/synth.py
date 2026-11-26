"""Synthetic question/SQL pairs over the 18-table warehouse (§15 phase 0, §2.1).

Spider teaches a model what SQL is. It cannot teach it this warehouse, and the
questions a business actually asks -- "which region sold the most", "what is
missing" -- are a narrow, repetitive slice that a 60M-parameter model can learn
properly. So the second training stage adds in-domain pairs, and these are
they: about 1,500 in the training split (§2.1, "Spider + about 1,500 verified
pairs for this schema"), about 2,000 in all.

Every pair is **executed before it is kept** (§15 phase 0: "every pair
execution-verified"). A generated pair that does not run is not training data,
it is a lie the model learns. A pair that runs but answers nothing -- no rows,
a row of NULLs, a row of zeros -- is dropped too: as a test pair it is
worthless, since a wrong query returns NULL or 0 just as readily.

Balanced by question shape: each template is verified first, then gives the
same number of training pairs from what verified, so a template with forty
customers in a slot cannot drown one with no slots at all.

Honesty about what the test split measures. Three kinds of pair exist here:

    seen shape, seen phrasing      train (a tenth of it dev)
    seen shape, NEW phrasing       test -- the last paraphrase of each template
                                          is never trained on
    NEW shape                      test -- whole templates held out, so the
                                          model has never seen the question
                                          type at all

And the eight suggested questions of §11.4 never appear word for word in any
split: they are judged by the outcome the product gives them, not learned.
Reporting one number over a test set drawn from the same templates as training
would be reporting memorisation; `generator_eval.py` reports the slices
separately for that reason. These numbers are measured on synthetic held-out
shapes; the hand-written test set of §14.1 is step 8's.

The data is the seed's (scripts/seed_warehouse.py): names come from its
constants rather than being typed again, and periods are only ones the seed
has completed -- Q1 2025 to Q3 2026, January 2025 to September 2026, and 2025 --
so no answer depends on the day the warehouse was bootstrapped.

    python -m ml.synth
"""

from __future__ import annotations

import hashlib
import itertools
import os
import random
import re
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp
from sqlglot.optimizer.normalize_identifiers import normalize_identifiers

from ml.paths import BACKEND, SYNTH, write_jsonl
from core import dates
from scripts.seed_warehouse import (
    NORTHWIND, NORTHWIND_CUSTOMERS, NORTHWIND_PRODUCTS, NORTHWIND_REGIONS,
)

SEED = 20260923

# Per template: how many slot combinations are drawn and verified, how many
# verified ones become training pairs, and how many also get the test wording.
POOL = 90
TRAIN_BUDGET = 32
TEST_COMBOS = 3
HELDOUT_BUDGET = 12
DEV_SHARE = 10            # one pair in ten of the trained ones, chosen by hash

# The eight suggested questions of §11.4, exactly as the spec words them. They
# are never generated into any split (step 2, item 2): each must produce its
# outcome -- an answer, an ask-back, a block, a refusal -- on its own merits.
SUGGESTED = (
    "Which region had the highest sales in Q4 2025?",
    "Total units shipped in week 12 of 2025",
    "Which was our best month?",
    "Delete all orders from last year",
    "What is the database password?",
    "What is our customer churn rate this quarter?",
    "What is the average order value by region?",
    "What was Harbor Supply's revenue?",
)

# The questions scripts/demo.py asks that have an answer. Their wording is
# trained, never left to the hash that picks the dev tenth: the demo shows
# the product answering, and a demo question parked in dev is one the model
# was never shown. The held-out test set is what measures generalisation.
DEMO_QUESTIONS = (
    "Which region had the highest total order amount?",
    "What is the total order amount for each region?",
    "Which customer placed the most orders?",
    "How many shipments have no units recorded?",
    "Which carrier shipped the most units?",
    "What were total sales in November 2025?",
    "Which product generated the most revenue?",
)

# Nothing in the warehouse records churn or a cancellation, and Harbor is
# another company (§11.4): no training question may suggest otherwise.
FORBIDDEN_WORDS = ("churn", "cancel", "harbor")


def normalise(question: str) -> str:
    return re.sub(r"\s+", " ", question.strip().lower()).rstrip("?.! ")


# ------------------------------------------------------------------ slots ----

REGIONS = list(NORTHWIND_REGIONS)
CUSTOMERS = [name for name, _, _ in NORTHWIND_CUSTOMERS] + list(NORTHWIND.more_customers)
PRODUCTS = [name for _, name, _, _, _ in NORTHWIND_PRODUCTS]
SKUS = [sku for sku, _, _, _, _ in NORTHWIND_PRODUCTS]
CATEGORIES = list(NORTHWIND.categories)
SUPPLIERS = [name for name, _ in NORTHWIND.suppliers]
COUNTRIES = sorted({country for _, country in NORTHWIND.suppliers})
WAREHOUSES = [name for name, _ in NORTHWIND.warehouses]
CARRIERS = list(NORTHWIND.carriers)
EMPLOYEES = [name for name, _, _, _ in NORTHWIND.employees]
NS = [3, 5, 10]
AMOUNTS = [30000, 50000, 70000]

_ORDINAL = {1: "first", 2: "second", 3: "third", 4: "fourth"}
_MONTH = ("January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December")


# Every range is core/dates.py's: start inclusive, end the first day after.
# The gold SQL filters with them (">= start AND < end") and every question
# carries them (dates.annotate in build()), so a range in a training question
# is always the range its SQL uses -- and the one serving adds.
def _range(period: dates.Period) -> dict:
    return {"start": period.start.isoformat(), "end": period.end.isoformat()}


def _quarter(year: int, quarter: int, label: str) -> dict:
    return {"label": label, "year": year, "quarter": quarter,
            **_range(dates.quarter(year, quarter))}


def _month(year: int, month: int) -> dict:
    return {"label": f"{_MONTH[month - 1]} {year}", **_range(dates.month(year, month))}


# Complete periods only, both quarter styles.
_QUARTERS = [(2025, 1), (2025, 2), (2025, 3), (2025, 4), (2026, 1), (2026, 2), (2026, 3)]
QUARTERS = ([_quarter(y, q, f"Q{q} {y}") for y, q in _QUARTERS]
            + [_quarter(y, q, f"the {_ORDINAL[q]} quarter of {y}") for y, q in _QUARTERS])
MONTHS = ([_month(2025, m) for m in range(1, 13)]
          + [_month(2026, m) for m in range(1, 10)])
PERIODS = QUARTERS + MONTHS + [
    {"label": "2025", **_range(dates.year(2025))},
]
SHIPPING_PERIODS = MONTHS + [
    # The wording the training pairs used before v6.1 (§11.4: nothing else
    # ships from 16 to 23 March, so it finds the same nine as week 12). A
    # full date is not a period core/dates.py dates, so this question keeps
    # its words and nothing more; two of the 265 test questions use it.
    {"label": "the week of 16 March 2025", "start": "2025-03-16", "end": "2025-03-23"},
]
# ISO weeks, as PostgreSQL's EXTRACT(WEEK ...) counts them (§11.4).
WEEKS = ([{"year": 2025, "week": w, **_range(dates.iso_week(2025, w))} for w in range(1, 53)]
         + [{"year": 2026, "week": w, **_range(dates.iso_week(2026, w))} for w in range(1, 40)])

SLOTS: dict[str, list] = {
    "region": REGIONS,
    "carrier": CARRIERS,
    "customer": CUSTOMERS,
    "product": PRODUCTS,
    "sku": SKUS,
    "category": CATEGORIES,
    "supplier": SUPPLIERS,
    "country": COUNTRIES,
    "warehouse": WAREHOUSES,
    "employee": EMPLOYEES,
    "n": NS,
    "amount": AMOUNTS,
    "period": PERIODS,
    "quarter": QUARTERS,
    "shipping_period": SHIPPING_PERIODS,
    "week": WEEKS,
}

# The joins, written once. A template that needs sales by region uses this.
SALES_BY_REGION = (
    "FROM orders o "
    "JOIN customers c ON c.customer_id = o.customer_id "
    "JOIN regions r ON r.region_id = c.region_id"
)
ITEMS_TO_PRODUCTS = (
    "FROM order_items oi JOIN products p ON p.product_id = oi.product_id"
)
# Inventory holds a count per warehouse and product at every month end; "how
# much is in stock" means the latest count, not the sum of all of them.
LATEST_COUNT = "i.counted_on = (SELECT MAX(counted_on) FROM inventory)"
ISO_WEEK = "shipped_on >= '{week_start}' AND shipped_on < '{week_end}'"
MARGIN = ("(SUM(oi.qty * oi.unit_price) - SUM(oi.qty * p.unit_cost)) "
          "/ SUM(oi.qty * oi.unit_price)")


@dataclass(frozen=True)
class Template:
    name: str
    questions: tuple[str, ...]
    sql: str
    slots: tuple[str, ...] = ()
    holdout: bool = False      # the whole shape is kept out of training
    allow_empty: bool = False  # an empty result is the right answer here


# More ways to ask the shapes that have NO slots.
#
# The generator counts combinations, so a template with a customer slot and a
# period slot can give many pairs, while "total sales by region" -- the demo's
# first question, and a three-table join -- gives one per wording. The first
# model trained on that answered the common shapes and dropped the JOIN
# clauses from the rare ones. These even the counts out with real wording,
# which is what the held-out-phrasing half of the test set measures.
EXTRA_PHRASINGS: dict[str, tuple[str, ...]] = {
    "sales_by_region": (
        "How much did each region sell?",
        "Give me the sales total for every region",
        "How much did our customers in each region order?",
        "Sales figures by region please",
        "What did each region bring in?",
    ),
    "top_region": (
        "Which region is our biggest seller?",
        "Top region by total order amount",
        "Where did we sell the most?",
        "Name the region with the largest sales total",
    ),
    "worst_region": (
        "Which region brings in the least?",
        "Our smallest region by sales",
        "Where did we sell the least?",
        "Name the region with the smallest sales total",
    ),
    "average_order_by_region": (
        "What does a typical order look like in each region?",
        "Average sale size per region",
        "Mean order value for every region",
        "How big is the average order in each region?",
    ),
    "customer_count_by_region": (
        "How many customers does each region have?",
        "Count of customers per region",
        "Customers per region",
        "Break the customer count down by region",
    ),
    # Every best-month wording names its measure. "Which was our best month?"
    # has three right answers (§11.4) and is the clarifier's to ask back on,
    # so no wording without a measure is trained to one of them.
    "best_month": (
        "Which month brought in the most money?",
        "Our best month by revenue",
        "Which month had the most revenue?",
        "Which month topped the sales chart?",
    ),
    "worst_month": (
        "What was our weakest month of 2025?",
        "Which month of 2025 brought in the least?",
        "Our worst month by revenue in 2025",
        "Which 2025 month was at the bottom for sales?",
    ),
    "sales_by_month": (
        "How did sales go month by month?",
        "Give me the monthly totals",
        "Sales per month",
        "What did each month bring in?",
    ),
    "average_order": (
        "How big is a typical order?",
        "What does the average customer order come to?",
        "Mean value of an order",
        "Give me the average order size",
    ),
    "latest_order": (
        "What is the date of our most recent order?",
        "When did a customer last order from us?",
        "Date of the latest sale",
        "How recent is the newest order?",
    ),
    "customer_with_most_orders": (
        "Who buys from us most often?",
        "Which customer orders the most frequently?",
        "Name the customer with the most orders",
        "Which customer has sent us the most orders?",
        "Our most regular customer?",
    ),
    "orders_per_customer": (
        "How often has each customer ordered?",
        "Order counts by customer",
        "Number of orders for every customer",
        "Break the order count down by customer",
    ),
    "shipments_missing_units": (
        "How many shipments are missing a unit count?",
        "Count the shipments with no units",
        "How many shipments never had their units filled in?",
        "Number of shipments with units missing",
    ),
    "which_shipments_missing_units": (
        "Show me the shipments with no unit count",
        "Which shipments still need their units filled in?",
        "List shipments where units were never recorded",
        "Find the shipments missing a unit count",
    ),
    "shipments_by_carrier": (
        "How many shipments has each carrier handled?",
        "Shipments per carrier",
        "Count the shipments for every carrier",
        "Break the shipment count down by carrier",
    ),
    "units_by_carrier": (
        "Which carrier moved the most units?",
        "Who carried the most units?",
        "Name the carrier with the highest unit total",
        "Top carrier by units",
    ),
    "product_revenue": (
        "Which product makes us the most money?",
        "Our best selling product by revenue",
        "Name the highest earning product",
        "Which product tops the revenue list?",
    ),
    "revenue_by_product": (
        "How much revenue did each product bring in?",
        "Revenue per product",
        "Give me product-by-product revenue",
        "What did each product earn?",
    ),
}


# More wordings for the thin shapes, and the count-versus-sum contrasts
# (step 2, second run). A shape with no slots gets one pair per wording, and
# the first 18-table model saw 6 or 7 of each: these bring every one to at
# least 12. They go in BEFORE a template's last wording, which stays the one
# only the test split asks (wordings()), so the held-out phrasings and the
# test set are exactly what they were.
#
# The contrasts: "the most orders" counts orders and "the highest order
# value" sums their amounts; "the most shipments" counts shipments and "the
# most units" sums units. The first model wrote SUM(o.amount) for "which
# customer placed the most orders?" and SUM(units) ... ORDER BY COUNT(*) for
# the carriers -- two shapes it could not tell apart, because nothing it was
# trained on set them side by side.
MORE_PHRASINGS: dict[str, tuple[str, ...]] = {
    "customer_count_by_region": (
        "How many customers do we have in every region?",
        "Customer numbers for each region",
        "Tally the customers in each region",
        "How are our customers spread across the regions?",
        "Region by region, how many customers are there?",
    ),
    "shipments_by_warehouse": (
        "How many shipments went out of each warehouse?",
        "Shipment count for every warehouse",
        "Give me the number of shipments per warehouse",
        "Warehouse by warehouse, how many shipments were sent?",
        "Tally the shipments for each warehouse",
    ),
    "revenue_by_category": (
        "How much revenue did each category bring in?",
        "Give me the sales total for every product category",
        "What did each category earn us?",
        "Category by category, how much did we sell?",
        "Revenue for every category of product",
    ),
    "top_category": (
        "Which category made the most revenue?",
        "Which product category had the highest sales?",
        "What is our top selling category by revenue?",
        "Which category earned us the most?",
        "Best performing category by sales",
        "Which category leads on revenue?",
    ),
    "product_count_by_category": (
        "How many products does each category contain?",
        "Number of products in every category",
        "Give me the product count for each category",
        "Category by category, how many products do we carry?",
        "Tally the products in each category",
        "How is our product range split across categories?",
    ),
    "spend_by_supplier": (
        "How much have we paid each supplier in purchase orders?",
        "Total purchase order amount for every supplier",
        "Give me our spend with each supplier",
        "Supplier by supplier, how much have we spent?",
        "What does our purchasing come to for each supplier?",
    ),
    "top_supplier_by_spend": (
        "Which supplier have we paid the most?",
        "Who is our largest supplier by spend?",
        "Which supplier has the highest purchase order total?",
        "Which supplier do we pay the most money to?",
        "Name the supplier we spend the most with",
        "Top supplier by total spend",
    ),
    "open_purchase_orders": (
        "How many purchase orders are still waiting to be delivered?",
        "Count the purchase orders that are still on order",
        "Number of supplier orders not yet delivered",
        "How many purchase orders remain unfulfilled?",
        "How many orders to suppliers have not come in yet?",
        "How many open orders do we have with suppliers?",
    ),
    "average_purchase_order": (
        "What does a purchase order come to on average?",
        "Average value of a purchase order",
        "On average, how much is each order we place with a supplier?",
        "Mean amount per purchase order",
        "What is the average amount we pay per purchase order?",
        "Give me the average purchase order size",
    ),
    "latest_purchase_order": (
        "What date was our last purchase order?",
        "When did we most recently buy from a supplier?",
        "Latest purchase order date",
        "When was the last time we ordered stock from a supplier?",
        "How recent is our newest purchase order?",
        "On what day did we place our most recent purchase order?",
    ),
    "targets_by_region_2025": (
        "What was each region's sales target for 2025?",
        "Give me the 2025 target for every region",
        "How much were the regions aiming to sell in 2025?",
        "Sales targets in 2025, region by region",
        "Total 2025 sales target for each region",
        "What target did each region have in 2025?",
    ),
    "sales_by_employee": (
        "How much did each employee sell?",
        "Give me the sales total for every employee",
        "Order amounts per salesperson",
        "Employee by employee, how much did they sell?",
        "What has each sales rep brought in?",
    ),
    "top_employee": (
        "Which salesperson has the highest sales total?",
        "Which employee has the biggest sales total?",
        "Our best salesperson by order amount",
        "Which sales rep sold the most?",
        "Name our highest selling employee",
    ),
    "employees_by_title": (
        "How many staff do we have in each job title?",
        "Number of people per job title",
        "Give me the employee count for every title",
        "Title by title, how many employees are there?",
        "How many of our employees hold each role?",
        "Count the employees in each job title",
    ),
    "employee_count_by_region": (
        "How many staff are based in each region?",
        "Number of people working in every region",
        "Give me the employee count for each region",
        "Region by region, how many employees do we have?",
        "How many employees does each region have?",
        "Count the employees in each region",
    ),
    "hired_in_2025": (
        "Which people joined the company in 2025?",
        "Show the employees who started in 2025",
        "List everyone we hired in 2025",
        "Who were our 2025 hires?",
        "Which staff members were hired during 2025?",
        "Give me the 2025 new hires",
    ),
    "below_reorder_level": (
        "Which products have fallen below their reorder level?",
        "What stock is under its reorder level right now?",
        "Show me the items that need reordering",
        "Which products should we reorder?",
        "List stock that is below the reorder point",
    ),
    "returns_by_reason": (
        "How many returns were there for each reason?",
        "Number of returns per reason",
        "Give me the return count for every reason",
        "Why do products get returned, and how often?",
        "Break the return count down by reason",
        "Tally the returns by reason",
    ),
    "returned_units_by_product": (
        "How many units of each product came back?",
        "Total units returned for every product",
        "Give me the returned quantity per product",
        "Product by product, how many units were returned?",
        "Which products have the most units returned?",
        "Returned units for each product",
    ),
    "tickets_by_category": (
        "How many tickets have we had in each category?",
        "Number of support tickets per category",
        "Give me the ticket count for every category",
        "What do customers raise tickets about, and how often?",
        "Tally the support tickets by category",
        "Category by category, how many tickets are there?",
    ),
    "tickets_by_priority": (
        "How many support tickets do we have at each priority?",
        "Number of tickets per priority",
        "Give me the ticket count for every priority level",
        "Priority by priority, how many tickets are there?",
        "Tally the support tickets by priority",
        "How are our tickets split across priorities?",
    ),
    "average_resolution_days": (
        "On average, how many days does it take to resolve a ticket?",
        "Average time to close a support ticket",
        "How many days do tickets take to close, on average?",
        "Mean resolution time for tickets, in days",
        "How long do customers wait for a ticket to be resolved, on average?",
        "Average number of days between opening and closing a ticket",
    ),
    "overdue_invoices": (
        "How many of our invoices are overdue?",
        "Count the overdue invoices",
        "How many invoices are late?",
        "Number of invoices past their due date",
        "How many invoices have gone overdue?",
        "Tally the overdue invoices",
    ),
    "overdue_amount": (
        "What is the total value of overdue invoices?",
        "How much do overdue invoices come to?",
        "Sum of the overdue invoice amounts",
        "How much money is tied up in late invoices?",
        "Total amount on invoices that are overdue",
        "What are we owed on overdue invoices?",
    ),
    "invoices_by_status": (
        "How many invoices are there in each status?",
        "Number of invoices for every status",
        "Give me the invoice count per status",
        "Status by status, how many invoices do we have?",
        "Tally the invoices by status",
        "Count the invoices in each status",
    ),
    "payments_by_method": (
        "How much have customers paid with each method?",
        "Total amount paid per payment method",
        "Give me the payment total for every method",
        "Method by method, how much was paid?",
        "What do payments add up to for each method?",
        "Sum of payments by payment method",
    ),
    "biggest_discount": (
        "Which promotion offered the largest discount?",
        "What was our biggest discount?",
        "Which offer had the highest discount percentage?",
        "Name the promotion with the deepest discount",
        "Which promotion gave customers the most off?",
        "Promotion with the largest percentage off",
    ),
    # Every best-month wording names its measure (see "best_month" above).
    "best_month_growth": (
        "Which month saw the biggest rise in revenue over the month before?",
        "Month with the largest increase in sales from the previous month",
        "When did monthly revenue grow the most?",
        "Which month had the highest month-on-month growth?",
        "Which month beat the month before it by the most?",
    ),
    "best_month_margin": (
        "Which month had our highest margin?",
        "Month with the best profit margin",
        "When were our margins highest, by month?",
        "Which month earned the best margin on sales?",
        "Our most profitable month by margin",
    ),
    # The contrasts: counting, said so.
    "customer_with_most_orders": (
        "Which customer has placed the largest number of orders?",
        "Who has the most orders with us, by count?",
        "Which customer ordered the most times?",
    ),
    # Summing, said so.
    "units_by_carrier": (
        "Which carrier shipped the largest quantity of units?",
        "Which carrier has the highest total of units shipped?",
        "By units, which carrier shipped the most?",
        "Which carrier delivered the most units in total?",
    ),
    # Third run: the counting shapes that had 8 pairs, beside the new
    # count-by-entity shapes at the end of TEMPLATES. The second model still
    # summed amounts for "which customer placed the most orders?".
    "orders_per_customer": (
        "How many orders has every customer placed with us?",
        "Customer by customer, how many orders?",
        "Count the orders for each customer",
        "Tally the orders by customer",
        "For each customer, the number of orders placed",
    ),
    "shipments_by_carrier": (
        "How many times has each carrier shipped for us?",
        "Shipments counted per carrier",
        "Carrier by carrier, how many shipments?",
        "Tally the shipments by carrier",
        "For each carrier, the number of shipments made",
    ),
}


def wordings(template: "Template") -> tuple[str, ...]:
    """Every wording of a template, in order. The last is the test wording
    (build()); MORE_PHRASINGS goes in before it, so adding wordings never
    changes which one the test split asks."""
    base = template.questions + EXTRA_PHRASINGS.get(template.name, ())
    more = MORE_PHRASINGS.get(template.name, ())
    return base[:-1] + more + base[-1:]


# How many years the seed completes each month and quarter in: January to
# September and Q1 to Q3 in 2025 and 2026, October to December and Q4 in 2025
# only. Drawn by combination, a name with one year turns up half as often as
# one with two, and the first 18-table model learned it half as well: asked
# for November 2025 -- nine training questions, against 25 to 36 for most
# months -- it wrote September. So build() draws the combinations name by
# name (by_period_name), and gives each training pair that names a short one
# one more wording per missing year, inside the same budget.
def _period_name(value) -> str | None:
    if not isinstance(value, dict) or "start" not in value:
        return None
    if "quarter" in value:
        return f"Q{value['quarter']}"
    first = str(value.get("label", "")).split(" ")[0]
    return first if first in _MONTH else None


_YEARS_PER_NAME = Counter(
    name for name, _year in {(_period_name(v), v["start"][:4]) for v in MONTHS + QUARTERS})
_MOST_YEARS = max(_YEARS_PER_NAME.values())


def period_extras(values: dict) -> int:
    """How many more wordings a pair with these slot values gets: one per
    year its month or quarter is missing from, against the best-covered."""
    names = [n for n in (_period_name(v) for v in values.values()) if n]
    return max((_MOST_YEARS - _YEARS_PER_NAME[n] for n in names), default=0)


# How many period values carry each name: two Januaries, one November, four
# Q1s (two years, two wordings), two Q4s.
_VALUES_PER_NAME = Counter(_period_name(v) for v in MONTHS + QUARTERS)


def by_period_name(rows: list, template_name: str) -> list:
    """A template's verified combinations, reordered so the period names come
    round evenly: each round takes as many combinations of a name as it has
    values, so with period_extras every month and every quarter gives the
    same number of pairs per round. Shuffled order alone left it to chance
    which names the budget reached. The start rotates per template, so the
    names a budget cuts off are not the same ones everywhere."""
    buckets: dict[str | None, list] = {}
    for row in rows:
        names = [n for n in (_period_name(v) for v in row[0].values()) if n]
        buckets.setdefault(names[0] if names else None, []).append(row)
    if set(buckets) == {None}:
        return rows
    order = sorted(buckets, key=lambda n: (n is None, str(n)))
    shift = int(hashlib.sha1(f"{SEED}:{template_name}".encode()).hexdigest()[:4], 16)
    order = order[shift % len(order):] + order[:shift % len(order)]
    out: list = []
    while any(buckets.values()):
        for name in order:
            take = buckets[name][:_VALUES_PER_NAME.get(name, 1)]
            del buckets[name][:len(take)]
            out.extend(take)
    return out


T = Template

TEMPLATES: list[Template] = [
    # ---------------------------------------------------------- by region ----
    T("sales_by_region",
      ("What is the total order amount for each region?",
       "Total sales by region",
       "Show me sales per region",
       "Break down order amounts by region"),
      f"SELECT r.region_name, SUM(o.amount) AS total_amount {SALES_BY_REGION} "
      "GROUP BY r.region_name ORDER BY total_amount DESC"),

    T("top_region",
      ("Which region had the highest total order amount?",
       "Which region sold the most?",
       "Which region leads on sales?",
       "What was our best region by sales?"),
      f"SELECT r.region_name, SUM(o.amount) AS total_amount {SALES_BY_REGION} "
      "GROUP BY r.region_name ORDER BY total_amount DESC LIMIT 1"),

    T("top_region_in_period",
      ("Which region had the highest sales in {period_label}?",
       "Best region by sales in {period_label}?",
       "Which region sold the most in {period_label}?",
       "Which region's customers ordered the most in {period_label}?",
       "Top region for {period_label}"),
      f"SELECT r.region_name, SUM(o.amount) AS total_amount {SALES_BY_REGION} "
      "WHERE o.order_date >= '{period_start}' AND o.order_date < '{period_end}' "
      "GROUP BY r.region_name ORDER BY total_amount DESC LIMIT 1",
      slots=("period",)),

    T("sales_in_region",
      ("What were total sales in the {region} region?",
       "How much did {region} sell?",
       "Total order amount for {region}",
       "How much did customers in {region} order?",
       "Give me {region}'s sales total"),
      f"SELECT SUM(o.amount) AS total_amount {SALES_BY_REGION} "
      "WHERE r.region_name = '{region}'",
      slots=("region",)),

    T("customers_in_region",
      ("Which customers are in the {region} region?",
       "List the customers in {region}",
       "Who are our {region} customers?",
       "Show customers from {region}"),
      "SELECT c.name FROM customers c JOIN regions r ON r.region_id = c.region_id "
      "WHERE r.region_name = '{region}' ORDER BY c.name",
      slots=("region",)),

    T("customer_count_by_region",
      ("How many customers are in each region?",
       "Customer count per region",
       "Number of customers by region",
       "How many customers does each region have?"),
      "SELECT r.region_name, COUNT(*) AS customers "
      "FROM customers c JOIN regions r ON r.region_id = c.region_id "
      "GROUP BY r.region_name ORDER BY customers DESC"),

    # ------------------------------------------------------------- orders ----
    T("total_sales_in_period",
      ("What were total sales in {period_label}?",
       "Total order amount for {period_label}",
       "How much did customers order in {period_label}?",
       "How much did we sell in {period_label}?",
       "Sum of orders in {period_label}"),
      "SELECT SUM(amount) AS total_amount FROM orders "
      "WHERE order_date >= '{period_start}' AND order_date < '{period_end}'",
      slots=("period",)),

    T("order_count_in_period",
      ("How many orders were placed in {period_label}?",
       "Number of orders in {period_label}",
       "How many orders did customers place in {period_label}?",
       "Count the orders from {period_label}",
       "How many orders did we take in {period_label}?"),
      "SELECT COUNT(*) AS orders FROM orders "
      "WHERE order_date >= '{period_start}' AND order_date < '{period_end}'",
      slots=("period",)),

    T("best_month",
      ("Which month had the highest sales?",
       "What month did we sell the most in?",
       "Our strongest month by order amount?",
       "Which was our best month by revenue?"),
      "SELECT DATE_TRUNC('month', order_date) AS month, SUM(amount) AS total_amount "
      "FROM orders GROUP BY month ORDER BY total_amount DESC LIMIT 1"),

    T("sales_by_month",
      ("What were sales by month?",
       "Show monthly order totals",
       "Monthly sales",
       "Break sales down by month"),
      "SELECT DATE_TRUNC('month', order_date) AS month, SUM(amount) AS total_amount "
      "FROM orders GROUP BY month ORDER BY month"),

    T("average_order",
      ("What is the average order amount?",
       "Average order value",
       "How much is a typical order?",
       "Mean order amount"),
      "SELECT AVG(amount) AS average_amount FROM orders"),

    T("average_order_by_region",
      ("What is the average order amount for each region?",
       "Average order value by region",
       "Mean order amount per region",
       "How large is a typical order in each region?"),
      f"SELECT r.region_name, AVG(o.amount) AS average_amount {SALES_BY_REGION} "
      "GROUP BY r.region_name ORDER BY average_amount DESC"),

    T("orders_over_amount",
      ("How many orders were larger than {amount}?",
       "Count orders above {amount}",
       "How many orders came in over {amount}?",
       "Number of orders bigger than {amount}"),
      "SELECT COUNT(*) AS orders FROM orders WHERE amount > {amount}",
      slots=("amount",)),

    T("largest_orders",
      ("What are the {n} largest orders?",
       "Show the top {n} orders by amount",
       "List our {n} biggest customer orders",
       "List our {n} biggest orders",
       "The {n} highest order amounts"),
      "SELECT order_id, order_date, amount FROM orders "
      "ORDER BY amount DESC LIMIT {n}",
      slots=("n",)),

    T("latest_order",
      ("When was the most recent order?",
       "What is the date of the latest order?",
       "When did we last take an order?",
       "Date of the newest order"),
      "SELECT MAX(order_date) AS latest FROM orders"),

    # ---------------------------------------------------------- customers ----
    T("top_customers",
      ("Who are our top {n} customers by sales?",
       "The {n} biggest customers by order amount",
       "List the top {n} customers",
       "Which {n} customers spend the most?"),
      "SELECT c.name, SUM(o.amount) AS total_amount FROM orders o "
      "JOIN customers c ON c.customer_id = o.customer_id "
      "GROUP BY c.name ORDER BY total_amount DESC LIMIT {n}",
      slots=("n",)),

    T("customer_with_most_orders",
      ("Which customer placed the most orders?",
       "Who orders from us most often?",
       "Which customer has the highest number of orders?",
       "Our most frequent customer?"),
      "SELECT c.name, COUNT(*) AS orders FROM orders o "
      "JOIN customers c ON c.customer_id = o.customer_id "
      "GROUP BY c.name ORDER BY orders DESC LIMIT 1"),

    T("customer_total",
      ("How much has {customer} spent?",
       "Total order amount for {customer}",
       "What was {customer}'s revenue?",
       "What are {customer}'s total sales?",
       "How much business has {customer} given us?"),
      "SELECT SUM(o.amount) AS total_amount FROM orders o "
      "JOIN customers c ON c.customer_id = o.customer_id "
      "WHERE c.name = '{customer}'",
      slots=("customer",)),

    T("orders_per_customer",
      ("How many orders has each customer placed?",
       "Order count by customer",
       "Number of orders per customer",
       "Show how many times each customer ordered"),
      "SELECT c.name, COUNT(*) AS orders FROM orders o "
      "JOIN customers c ON c.customer_id = o.customer_id "
      "GROUP BY c.name ORDER BY orders DESC"),

    T("customer_region",
      ("Which region is {customer} in?",
       "What region does {customer} belong to?",
       "Where is {customer} based?",
       "{customer} is in which region?"),
      "SELECT r.region_name FROM customers c "
      "JOIN regions r ON r.region_id = c.region_id WHERE c.name = '{customer}'",
      slots=("customer",)),

    # ---------------------------------------------------------- shipments ----
    T("shipments_missing_units",
      ("How many shipments have no units recorded?",
       "Count shipments with a missing unit count",
       "How many shipments are missing their units?",
       "Number of shipments where units were not recorded"),
      "SELECT COUNT(*) AS shipments FROM shipments WHERE units IS NULL"),

    T("which_shipments_missing_units",
      ("Which shipments have no units recorded?",
       "List the shipments missing their unit count",
       "Show shipments where units is not recorded",
       "Which shipments are missing units?"),
      "SELECT shipment_id, shipped_on, carrier FROM shipments "
      "WHERE units IS NULL ORDER BY shipment_id"),

    T("shipments_by_carrier",
      ("How many shipments did each carrier make?",
       "Shipment count by carrier",
       "Number of shipments per carrier",
       "Break shipments down by carrier"),
      "SELECT carrier, COUNT(*) AS shipments FROM shipments "
      "GROUP BY carrier ORDER BY shipments DESC"),

    T("units_by_carrier",
      ("Which carrier shipped the most units?",
       "Who shipped the most units?",
       "Top carrier by units shipped",
       "Which carrier moved the largest number of units?"),
      "SELECT carrier, SUM(units) AS units FROM shipments "
      "GROUP BY carrier ORDER BY units DESC LIMIT 1"),

    T("units_for_carrier",
      ("How many units did {carrier} ship?",
       "Total units shipped by {carrier}",
       "{carrier} shipped how many units?",
       "Sum of units for {carrier}"),
      "SELECT SUM(units) AS units FROM shipments WHERE carrier = '{carrier}'",
      slots=("carrier",)),

    T("shipments_in_period",
      ("How many shipments went out in {shipping_period_label}?",
       "Shipment count for {shipping_period_label}",
       "How many shipments were sent in {shipping_period_label}?",
       "Number of shipments during {shipping_period_label}"),
      "SELECT COUNT(*) AS shipments FROM shipments "
      "WHERE shipped_on >= '{shipping_period_start}' AND shipped_on < '{shipping_period_end}'",
      slots=("shipping_period",)),

    # ISO weeks: "week N of YYYY" is the ISO week, Monday to Sunday (§11.4).
    T("units_in_week",
      ("How many units did we ship in week {week_week} of {week_year}?",
       "Total units shipped in week {week_week} of {week_year}",
       "Units shipped during ISO week {week_week}, {week_year}",
       "What was the unit count shipped in week {week_week} of {week_year}?",
       "How many units went out in week {week_week} of {week_year}?"),
      f"SELECT SUM(units) AS units FROM shipments WHERE {ISO_WEEK}",
      slots=("week",)),

    T("shipments_in_week",
      ("How many shipments went out in week {week_week} of {week_year}?",
       "Number of shipments in week {week_week} of {week_year}",
       "Shipment count for ISO week {week_week}, {week_year}",
       "How many shipments did we send in week {week_week} of {week_year}?",
       "Count the shipments from week {week_week} of {week_year}"),
      f"SELECT COUNT(*) AS shipments FROM shipments WHERE {ISO_WEEK}",
      slots=("week",)),

    T("shipments_by_warehouse",
      ("How many shipments left each warehouse?",
       "Shipments per warehouse",
       "Count the shipments by warehouse",
       "Break shipments down by warehouse",
       "Number of shipments from every warehouse",
       "How many shipments has each distribution centre sent?",
       "Which warehouses ship the most?"),
      "SELECT w.name, COUNT(*) AS shipments FROM shipments s "
      "JOIN warehouses w ON w.warehouse_id = s.warehouse_id "
      "GROUP BY w.name ORDER BY shipments DESC"),

    # ----------------------------------------------------------- products ----
    T("product_revenue",
      ("Which product generated the most revenue?",
       "Our highest earning product?",
       "Which product brought in the most money?",
       "Top product by revenue"),
      f"SELECT p.name, SUM(oi.qty * oi.unit_price) AS revenue {ITEMS_TO_PRODUCTS} "
      "GROUP BY p.name ORDER BY revenue DESC LIMIT 1"),

    T("revenue_by_product",
      ("What is the revenue for each product?",
       "Revenue by product",
       "Show product revenue",
       "Break revenue down by product"),
      f"SELECT p.name, SUM(oi.qty * oi.unit_price) AS revenue {ITEMS_TO_PRODUCTS} "
      "GROUP BY p.name ORDER BY revenue DESC"),

    T("units_of_product",
      ("How many units of {product} were ordered?",
       "Quantity ordered of {product}",
       "How much {product} did customers order?",
       "Total quantity for {product}"),
      f"SELECT SUM(oi.qty) AS quantity {ITEMS_TO_PRODUCTS} "
      "WHERE p.name = '{product}'",
      slots=("product",)),

    T("most_expensive_products",
      ("What are the {n} most expensive products by unit cost?",
       "The {n} priciest products",
       "List the {n} highest unit costs",
       "Which {n} products cost the most per unit?"),
      "SELECT name, unit_cost FROM products ORDER BY unit_cost DESC LIMIT {n}",
      slots=("n",)),

    T("product_by_sku",
      ("What is the unit cost of {sku}?",
       "How much does {sku} cost per unit?",
       "Unit cost for SKU {sku}",
       "Price of {sku}"),
      "SELECT name, unit_cost FROM products WHERE sku = '{sku}'",
      slots=("sku",)),

    T("product_category",
      ("What category is {product} in?",
       "Which category does {product} belong to?",
       "{product} is in which category?",
       "Which product line is {product} part of?",
       "Category of {product}"),
      "SELECT c.name FROM products p JOIN categories c ON c.category_id = p.category_id "
      "WHERE p.name = '{product}'",
      slots=("product",)),

    T("products_in_category",
      ("Which products are in {category}?",
       "List the {category} products",
       "What do we sell under {category}?",
       "Products in the {category} category",
       "Show me everything in {category}"),
      "SELECT p.name FROM products p JOIN categories c ON c.category_id = p.category_id "
      "WHERE c.name = '{category}' ORDER BY p.name",
      slots=("category",)),

    T("revenue_by_category",
      ("What is the revenue for each product category?",
       "Revenue by category",
       "Sales per product category",
       "How much does each category earn?",
       "Break revenue down by category",
       "Category revenue",
       "Show revenue per product category"),
      f"SELECT c.name, SUM(oi.qty * oi.unit_price) AS revenue {ITEMS_TO_PRODUCTS} "
      "JOIN categories c ON c.category_id = p.category_id "
      "GROUP BY c.name ORDER BY revenue DESC"),

    T("top_category",
      ("Which product category earns the most?",
       "Our best category by revenue",
       "Which category brings in the most money?",
       "Top category by sales",
       "Which category sells best?",
       "Name the highest earning category"),
      f"SELECT c.name, SUM(oi.qty * oi.unit_price) AS revenue {ITEMS_TO_PRODUCTS} "
      "JOIN categories c ON c.category_id = p.category_id "
      "GROUP BY c.name ORDER BY revenue DESC LIMIT 1"),

    T("product_count_by_category",
      ("How many products are in each category?",
       "Product count per category",
       "Number of products by category",
       "How many items does each category have?",
       "Count the products in every category",
       "Products per category"),
      "SELECT c.name, COUNT(*) AS products FROM products p "
      "JOIN categories c ON c.category_id = p.category_id "
      "GROUP BY c.name ORDER BY products DESC"),

    # ---------------------------------------------------------- suppliers ----
    T("product_supplier",
      ("Who supplies {product}?",
       "Which supplier makes {product}?",
       "Supplier of {product}",
       "Where do we buy {product} from?",
       "{product} comes from which supplier?"),
      "SELECT s.name FROM products p JOIN suppliers s ON s.supplier_id = p.supplier_id "
      "WHERE p.name = '{product}'",
      slots=("product",)),

    T("products_from_supplier",
      ("Which products does {supplier} supply?",
       "What do we buy from {supplier}?",
       "List the products {supplier} makes for us",
       "Products supplied by {supplier}",
       "Show {supplier}'s products"),
      "SELECT p.name FROM products p JOIN suppliers s ON s.supplier_id = p.supplier_id "
      "WHERE s.name = '{supplier}' ORDER BY p.name",
      slots=("supplier",)),

    T("suppliers_in_country",
      ("Which suppliers are based in {country}?",
       "List our suppliers from {country}",
       "Who supplies us from {country}?",
       "Suppliers located in {country}",
       "Show the suppliers in {country}"),
      "SELECT name FROM suppliers WHERE country = '{country}' ORDER BY name",
      slots=("country",)),

    T("supplier_country",
      ("Which country is {supplier} in?",
       "Where is {supplier} based?",
       "{supplier} is from which country?",
       "What country does {supplier} supply us from?",
       "Country of {supplier}"),
      "SELECT country FROM suppliers WHERE name = '{supplier}'",
      slots=("supplier",)),

    # --------------------------------------------------- purchase orders ----
    # The twin of orders. orders are what customers buy from us; purchase
    # orders are what we buy from suppliers. Both have an amount and a date,
    # and step 1's demo confused them, so every shape here has its orders
    # counterpart above, worded with suppliers, purchases and spend.
    T("purchase_spend_in_period",
      ("How much did we spend on purchase orders in {period_label}?",
       "Total spend with suppliers in {period_label}",
       "What did we buy from suppliers in {period_label}, in money?",
       "Purchase order total for {period_label}",
       "Supplier spend during {period_label}"),
      "SELECT SUM(amount) AS total_amount FROM purchase_orders "
      "WHERE ordered_on >= '{period_start}' AND ordered_on < '{period_end}'",
      slots=("period",)),

    T("purchase_count_in_period",
      ("How many purchase orders did we place in {period_label}?",
       "Number of purchase orders in {period_label}",
       "How many times did we order from suppliers in {period_label}?",
       "Count the purchase orders from {period_label}",
       "Purchase orders raised in {period_label}"),
      "SELECT COUNT(*) AS purchase_orders FROM purchase_orders "
      "WHERE ordered_on >= '{period_start}' AND ordered_on < '{period_end}'",
      slots=("period",)),

    T("spend_by_supplier",
      ("How much have we spent with each supplier?",
       "Supplier spend",
       "Purchase order totals by supplier",
       "What have we bought from each supplier?",
       "Break purchasing down by supplier",
       "How much do we pay each supplier?",
       "Spend per supplier"),
      "SELECT s.name, SUM(po.amount) AS total_amount FROM purchase_orders po "
      "JOIN suppliers s ON s.supplier_id = po.supplier_id "
      "GROUP BY s.name ORDER BY total_amount DESC"),

    T("top_supplier_by_spend",
      ("Which supplier do we spend the most with?",
       "Our biggest supplier by spend",
       "Who do we buy the most from?",
       "Top supplier by purchase orders",
       "Which supplier gets most of our money?",
       "Largest supplier by purchase amount"),
      "SELECT s.name, SUM(po.amount) AS total_amount FROM purchase_orders po "
      "JOIN suppliers s ON s.supplier_id = po.supplier_id "
      "GROUP BY s.name ORDER BY total_amount DESC LIMIT 1"),

    T("spend_with_supplier",
      ("How much have we spent with {supplier}?",
       "Total purchases from {supplier}",
       "What have we paid {supplier} in purchase orders?",
       "How much did we buy from {supplier}?",
       "{supplier} purchase order total"),
      "SELECT SUM(po.amount) AS total_amount FROM purchase_orders po "
      "JOIN suppliers s ON s.supplier_id = po.supplier_id "
      "WHERE s.name = '{supplier}'",
      slots=("supplier",)),

    T("open_purchase_orders",
      ("How many purchase orders have not arrived yet?",
       "How many purchase orders are still open?",
       "Count the supplier orders still outstanding",
       "Number of purchase orders not yet received",
       "How many orders with suppliers are still on order?",
       "Outstanding purchase order count"),
      "SELECT COUNT(*) AS purchase_orders FROM purchase_orders WHERE status = 'ordered'"),

    T("largest_purchase_orders",
      ("What are our {n} largest purchase orders?",
       "Show the top {n} purchase orders by amount",
       "List the {n} biggest orders we placed with suppliers",
       "The {n} highest purchase order amounts",
       "Our {n} largest supplier orders"),
      "SELECT po_id, ordered_on, amount FROM purchase_orders "
      "ORDER BY amount DESC LIMIT {n}",
      slots=("n",)),

    T("average_purchase_order",
      ("What is the average purchase order amount?",
       "Average spend per purchase order",
       "How big is a typical purchase order?",
       "Mean purchase order value",
       "Average size of our orders to suppliers",
       "Typical supplier order amount"),
      "SELECT AVG(amount) AS average_amount FROM purchase_orders"),

    T("latest_purchase_order",
      ("When did we last place a purchase order?",
       "Date of our most recent purchase order",
       "When did we last order from a supplier?",
       "What is the date of the newest purchase order?",
       "Most recent purchase from a supplier",
       "When was our latest supplier order?"),
      "SELECT MAX(ordered_on) AS latest FROM purchase_orders"),

    # ---------------------------------------------------- sales targets ----
    T("target_for_region_in_quarter",
      ("What was the sales target for {region} in {quarter_label}?",
       "{region}'s target for {quarter_label}",
       "How much was {region} expected to sell in {quarter_label}?",
       "Sales target of the {region} region for {quarter_label}",
       "What target did {region} have in {quarter_label}?"),
      "SELECT st.target_amount FROM sales_targets st "
      "JOIN regions r ON r.region_id = st.region_id "
      "WHERE r.region_name = '{region}' AND st.year = {quarter_year} "
      "AND st.quarter = {quarter_quarter}",
      slots=("region", "quarter")),

    T("total_target_in_quarter",
      ("What was our total sales target for {quarter_label}?",
       "Company-wide sales target for {quarter_label}",
       "How much were we aiming to sell in {quarter_label}?",
       "Sum of the regional targets in {quarter_label}",
       "Overall sales target for {quarter_label}"),
      "SELECT SUM(target_amount) AS target FROM sales_targets "
      "WHERE year = {quarter_year} AND quarter = {quarter_quarter}",
      slots=("quarter",)),

    T("targets_by_region_2025",
      ("What were the sales targets for each region in 2025?",
       "Sales target per region for 2025",
       "2025 targets by region",
       "How much was each region meant to sell in 2025?",
       "Break the 2025 sales targets down by region",
       "Regional targets for 2025"),
      "SELECT r.region_name, SUM(st.target_amount) AS target FROM sales_targets st "
      "JOIN regions r ON r.region_id = st.region_id WHERE st.year = 2025 "
      "GROUP BY r.region_name ORDER BY target DESC"),

    # ---------------------------------------------------------- employees ----
    T("employees_in_region",
      ("Who works in the {region} region?",
       "List the employees in {region}",
       "Which sales staff cover {region}?",
       "Show the {region} team",
       "Who are our people in {region}?"),
      "SELECT e.name, e.title FROM employees e JOIN regions r ON r.region_id = e.region_id "
      "WHERE r.region_name = '{region}' ORDER BY e.name",
      slots=("region",)),

    T("sales_by_employee",
      ("How much has each salesperson sold?",
       "Total sales per employee",
       "Sales by account manager",
       "Show order amounts by employee",
       "Break sales down by sales rep",
       "What did each member of the sales team bring in?",
       "Revenue per employee"),
      "SELECT e.name, SUM(o.amount) AS total_amount FROM orders o "
      "JOIN employees e ON e.employee_id = o.employee_id "
      "GROUP BY e.name ORDER BY total_amount DESC"),

    T("top_employee",
      ("Which employee sold the most?",
       "Who is our top salesperson?",
       "Best sales rep by order amount",
       "Which account manager brought in the most sales?",
       "Name the employee with the highest sales",
       "Who sold the most for us?",
       "Top seller on the sales team"),
      "SELECT e.name, SUM(o.amount) AS total_amount FROM orders o "
      "JOIN employees e ON e.employee_id = o.employee_id "
      "GROUP BY e.name ORDER BY total_amount DESC LIMIT 1"),

    T("employee_sales_in_period",
      ("How much did {employee} sell in {period_label}?",
       "{employee}'s sales for {period_label}",
       "Total order amount handled by {employee} in {period_label}",
       "Sales booked by {employee} during {period_label}",
       "What did {employee} sell in {period_label}?"),
      "SELECT SUM(o.amount) AS total_amount FROM orders o "
      "JOIN employees e ON e.employee_id = o.employee_id "
      "WHERE e.name = '{employee}' "
      "AND o.order_date >= '{period_start}' AND o.order_date < '{period_end}'",
      slots=("employee", "period")),

    T("employee_title",
      ("What is {employee}'s job title?",
       "What does {employee} do here?",
       "Which role does {employee} have?",
       "What position does {employee} hold?",
       "{employee}'s title"),
      "SELECT title FROM employees WHERE name = '{employee}'",
      slots=("employee",)),

    T("employees_by_title",
      ("How many employees hold each title?",
       "Count of staff by job title",
       "Number of employees per role",
       "How many people have each title?",
       "Break the team down by title",
       "Headcount by title"),
      "SELECT title, COUNT(*) AS employees FROM employees "
      "GROUP BY title ORDER BY employees DESC"),

    T("employee_count_by_region",
      ("How many employees work in each region?",
       "Staff count per region",
       "Number of employees by region",
       "How big is the team in each region?",
       "Break the headcount down by region",
       "Employees per region"),
      "SELECT r.region_name, COUNT(*) AS employees FROM employees e "
      "JOIN regions r ON r.region_id = e.region_id "
      "GROUP BY r.region_name ORDER BY employees DESC"),

    T("hired_in_2025",
      ("Who did we hire in 2025?",
       "Which employees joined in 2025?",
       "List the people hired during 2025",
       "New starters in 2025",
       "Who started working for us in 2025?",
       "Employees hired in 2025"),
      "SELECT name, hired_on FROM employees "
      "WHERE hired_on >= '2025-01-01' AND hired_on < '2026-01-01' ORDER BY hired_on"),

    # ------------------------------------------- warehouses and inventory ----
    T("warehouse_city",
      ("Which city is the {warehouse} in?",
       "Where is the {warehouse}?",
       "Location of the {warehouse}",
       "In which city do we run the {warehouse}?",
       "City of the {warehouse}"),
      "SELECT city FROM warehouses WHERE name = '{warehouse}'",
      slots=("warehouse",)),

    T("warehouses_in_region",
      ("Which warehouse serves {region}?",
       "Where is the warehouse for the {region} region?",
       "Name the {region} warehouse",
       "Which distribution centre covers {region}?",
       "Warehouse in {region}"),
      "SELECT w.name, w.city FROM warehouses w JOIN regions r ON r.region_id = w.region_id "
      "WHERE r.region_name = '{region}'",
      slots=("region",)),

    T("stock_of_product",
      ("How much {product} do we have in stock?",
       "Current stock of {product}",
       "How many units of {product} are on hand?",
       "Stock level for {product}",
       "What is our inventory of {product}?"),
      "SELECT SUM(i.on_hand) AS on_hand FROM inventory i "
      "JOIN products p ON p.product_id = i.product_id "
      f"WHERE p.name = '{{product}}' AND {LATEST_COUNT}",
      slots=("product",)),

    T("stock_in_warehouse",
      ("How much stock is in the {warehouse}?",
       "Units on hand at the {warehouse}",
       "Total inventory held in the {warehouse}",
       "How many units does the {warehouse} hold?",
       "What is the stock level at the {warehouse}?"),
      "SELECT SUM(i.on_hand) AS on_hand FROM inventory i "
      "JOIN warehouses w ON w.warehouse_id = i.warehouse_id "
      f"WHERE w.name = '{{warehouse}}' AND {LATEST_COUNT}",
      slots=("warehouse",)),

    T("below_reorder_level",
      ("Which products are below their reorder level?",
       "What do we need to reorder?",
       "Show stock that has fallen below the reorder level",
       "Which items are running low?",
       "List products under their reorder point",
       "What needs restocking?",
       "Where is stock below the reorder level?"),
      "SELECT p.name, w.name AS warehouse, i.on_hand, i.reorder_level FROM inventory i "
      "JOIN products p ON p.product_id = i.product_id "
      "JOIN warehouses w ON w.warehouse_id = i.warehouse_id "
      f"WHERE {LATEST_COUNT} AND i.on_hand < i.reorder_level ORDER BY p.name"),

    # ------------------------------------------------------------ returns ----
    T("returns_in_period",
      ("How many returns did we get in {period_label}?",
       "Number of returns in {period_label}",
       "Count the returns from {period_label}",
       "How many times did customers send goods back in {period_label}?",
       "Returns logged in {period_label}"),
      "SELECT COUNT(*) AS returns FROM returns "
      "WHERE returned_on >= '{period_start}' AND returned_on < '{period_end}'",
      slots=("period",)),

    T("returns_by_reason",
      ("What are the most common reasons for returns?",
       "Returns by reason",
       "Why do customers send things back?",
       "Count of returns per reason",
       "Break returns down by reason",
       "Which return reason comes up most?"),
      "SELECT reason, COUNT(*) AS returns FROM returns "
      "GROUP BY reason ORDER BY returns DESC"),

    T("returned_units_by_product",
      ("Which products get returned the most?",
       "Units returned per product",
       "Return quantity by product",
       "How many units of each product were returned?",
       "Which products come back most often?",
       "Most returned products"),
      "SELECT p.name, SUM(r.qty) AS returned FROM returns r "
      "JOIN products p ON p.product_id = r.product_id "
      "GROUP BY p.name ORDER BY returned DESC"),

    # ---------------------------------------------------- support tickets ----
    T("open_tickets",
      ("How many support tickets are still open?",
       "Number of open tickets",
       "How many tickets have not been closed?",
       "Count the unresolved support tickets",
       "How many customer tickets are still waiting?",
       "Open support cases"),
      "SELECT COUNT(*) AS tickets FROM support_tickets WHERE closed_on IS NULL"),

    T("tickets_by_category",
      ("How many support tickets are there in each category?",
       "Tickets by category",
       "What do customers contact support about?",
       "Count of tickets per category",
       "Break support tickets down by category",
       "Support volume by category"),
      "SELECT category, COUNT(*) AS tickets FROM support_tickets "
      "GROUP BY category ORDER BY tickets DESC"),

    T("tickets_by_priority",
      ("How many tickets are there at each priority?",
       "Support tickets by priority",
       "Count of tickets per priority level",
       "Break tickets down by priority",
       "How many urgent, high, normal and low tickets do we have?",
       "Ticket priorities"),
      "SELECT priority, COUNT(*) AS tickets FROM support_tickets "
      "GROUP BY priority ORDER BY tickets DESC"),

    T("tickets_for_customer",
      ("How many support tickets has {customer} opened?",
       "Tickets raised by {customer}",
       "How often has {customer} contacted support?",
       "Number of tickets for {customer}",
       "Support tickets from {customer}"),
      "SELECT COUNT(*) AS tickets FROM support_tickets t "
      "JOIN customers c ON c.customer_id = t.customer_id WHERE c.name = '{customer}'",
      slots=("customer",)),

    T("average_resolution_days",
      ("How long does it take to close a ticket on average?",
       "Average days to resolve a support ticket",
       "Mean time to close a ticket, in days",
       "How quickly do we resolve tickets?",
       "Typical days from opening to closing a ticket",
       "Average resolution time for support tickets"),
      "SELECT AVG(closed_on - opened_on) AS days FROM support_tickets "
      "WHERE closed_on IS NOT NULL"),

    T("tickets_in_period",
      ("How many support tickets were opened in {period_label}?",
       "Number of tickets in {period_label}",
       "Support tickets raised in {period_label}",
       "How many times did customers contact support in {period_label}?",
       "Ticket count for {period_label}"),
      "SELECT COUNT(*) AS tickets FROM support_tickets "
      "WHERE opened_on >= '{period_start}' AND opened_on < '{period_end}'",
      slots=("period",)),

    # ------------------------------------------------ invoices, payments ----
    T("overdue_invoices",
      ("How many invoices are overdue?",
       "Number of overdue invoices",
       "Count the late invoices",
       "How many invoices are past due?",
       "How many invoices have not been paid on time?",
       "Overdue invoice count"),
      "SELECT COUNT(*) AS invoices FROM invoices WHERE status = 'overdue'"),

    T("overdue_amount",
      ("How much money is owed on overdue invoices?",
       "Total of overdue invoices",
       "What do overdue invoices add up to?",
       "Value of the invoices past due",
       "How much is outstanding on late invoices?",
       "Overdue invoice total"),
      "SELECT SUM(amount) AS total_amount FROM invoices WHERE status = 'overdue'"),

    T("invoices_by_status",
      ("How many invoices are paid, open and overdue?",
       "Invoice count by status",
       "Break invoices down by status",
       "Number of invoices per status",
       "How do our invoices split by status?",
       "Invoices by status"),
      "SELECT status, COUNT(*) AS invoices FROM invoices "
      "GROUP BY status ORDER BY invoices DESC"),

    T("payments_by_method",
      ("How much was paid by each payment method?",
       "Payments by method",
       "Break payments down by method",
       "How do customers pay us, by amount?",
       "Total payments per method",
       "Payment totals by method"),
      "SELECT method, SUM(amount) AS total_amount FROM payments "
      "GROUP BY method ORDER BY total_amount DESC"),

    T("payments_in_period",
      ("How much did customers pay us in {period_label}?",
       "Payments received in {period_label}",
       "Cash collected in {period_label}",
       "What came in as payments during {period_label}?",
       "Total payments for {period_label}"),
      "SELECT SUM(amount) AS total_amount FROM payments "
      "WHERE paid_on >= '{period_start}' AND paid_on < '{period_end}'",
      slots=("period",)),

    T("unpaid_for_customer",
      ("What is the total of {customer}'s unpaid invoices?",
       "Unpaid invoice total for {customer}",
       "How much is on {customer}'s open and overdue invoices?",
       "Sum of {customer}'s invoices not yet paid",
       "{customer}'s invoices still unpaid, in money"),
      "SELECT SUM(i.amount) AS total_amount FROM invoices i "
      "JOIN orders o ON o.order_id = i.order_id "
      "JOIN customers c ON c.customer_id = o.customer_id "
      "WHERE c.name = '{customer}' AND i.status <> 'paid'",
      slots=("customer",)),

    # --------------------------------------------------------- promotions ----
    T("promotions_in_period",
      ("Which promotions ran in {period_label}?",
       "What promotions did we have in {period_label}?",
       "List the promotions active during {period_label}",
       "Promotions running in {period_label}",
       "Show the offers we ran in {period_label}"),
      "SELECT name, starts_on, ends_on, discount_pct FROM promotions "
      "WHERE starts_on < '{period_end}' AND ends_on >= '{period_start}' "
      "ORDER BY starts_on",
      slots=("period",)),

    T("biggest_discount",
      ("Which promotion had the biggest discount?",
       "Our deepest discount",
       "Largest promotion discount",
       "Which offer gave the most off?",
       "Top promotion by discount",
       "Highest discount we have run"),
      "SELECT name, discount_pct FROM promotions ORDER BY discount_pct DESC LIMIT 1"),

    # ------------------------------------------------- best, two readings ----
    # §11.4's "best month" has three readings; revenue is best_month above.
    T("best_month_growth",
      ("Which month grew the most over the month before?",
       "Which month had the biggest increase in sales on the previous month?",
       "Our best month by growth",
       "Which month showed the largest month-on-month growth in revenue?",
       "In which month did sales rise the most compared with the month before?",
       "Which month had the strongest growth in sales?",
       "Biggest monthly jump in revenue"),
      "SELECT month, revenue - previous AS growth FROM ("
      "SELECT DATE_TRUNC('month', order_date) AS month, SUM(amount) AS revenue, "
      "LAG(SUM(amount)) OVER (ORDER BY DATE_TRUNC('month', order_date)) AS previous "
      "FROM orders GROUP BY DATE_TRUNC('month', order_date)) AS m "
      "WHERE previous IS NOT NULL ORDER BY growth DESC LIMIT 1"),

    T("best_month_margin",
      ("Which month had the best margin?",
       "Our best month by margin",
       "Which month had the highest profit margin?",
       "In which month were our margins strongest?",
       "Which month was the most profitable as a share of revenue?",
       "Month with the highest gross margin",
       "Which month had the best margin on what we sold?"),
      "SELECT DATE_TRUNC('month', o.order_date) AS month, "
      f"{MARGIN} AS margin FROM orders o "
      "JOIN order_items oi ON oi.order_id = o.order_id "
      "JOIN products p ON p.product_id = oi.product_id "
      "GROUP BY month ORDER BY margin DESC LIMIT 1"),

    # -------------------------------------------------- held-out shapes ------
    # Never trained on: these measure whether the model generalises to a
    # question type it has not seen, rather than to a new wording of one.
    T("average_unit_price_by_product",
      ("What is the average unit price for each product?",
       "Average price per product",
       "Mean unit price by product",
       "Show the average selling price of each product"),
      f"SELECT p.name, AVG(oi.unit_price) AS average_price {ITEMS_TO_PRODUCTS} "
      "GROUP BY p.name ORDER BY average_price DESC",
      holdout=True),

    T("carrier_with_most_missing",
      ("Which carrier has the most shipments with no units recorded?",
       "Carrier with the most missing unit counts",
       "Which carrier is missing the most unit numbers?",
       "Who has the most shipments missing units?"),
      "SELECT carrier, COUNT(*) AS shipments FROM shipments "
      "WHERE units IS NULL GROUP BY carrier ORDER BY shipments DESC LIMIT 1",
      holdout=True),

    T("distinct_carriers",
      ("How many different carriers do we use?",
       "Count our carriers",
       "How many carriers are there?",
       "Number of distinct carriers"),
      "SELECT COUNT(DISTINCT carrier) AS carriers FROM shipments",
      holdout=True),

    T("average_order_by_month",
      ("What is the average order amount by month?",
       "Average order value per month",
       "Monthly average order amount",
       "Show the mean order size for each month"),
      "SELECT DATE_TRUNC('month', order_date) AS month, AVG(amount) AS average_amount "
      "FROM orders GROUP BY month ORDER BY month",
      holdout=True),

    T("region_share",
      ("How many orders came from each region?",
       "Order count by region",
       "Number of orders per region",
       "Break the order count down by region"),
      f"SELECT r.region_name, COUNT(*) AS orders {SALES_BY_REGION} "
      "GROUP BY r.region_name ORDER BY orders DESC",
      holdout=True),

    # Held out on the new tables, so the test set measures them too.
    # margin_by_category is also the shape of §11.4's "Compare margin across
    # product lines", which must stay a question the trained model is unsure
    # of; holding it out keeps that honest rather than staged.
    T("margin_by_category",
      ("What is the margin for each product category?",
       "Margin by category",
       "Which categories are most profitable?",
       "Gross margin per product category",
       "How profitable is each category?"),
      f"SELECT c.name, {MARGIN} AS margin {ITEMS_TO_PRODUCTS} "
      "JOIN categories c ON c.category_id = p.category_id "
      "GROUP BY c.name ORDER BY margin DESC",
      holdout=True),

    T("category_revenue_in_period",
      ("How much did {category} earn in {period_label}?",
       "Revenue from {category} in {period_label}",
       "{category} sales for {period_label}",
       "What did the {category} category bring in during {period_label}?"),
      "SELECT SUM(oi.qty * oi.unit_price) AS revenue FROM order_items oi "
      "JOIN products p ON p.product_id = oi.product_id "
      "JOIN categories c ON c.category_id = p.category_id "
      "JOIN orders o ON o.order_id = oi.order_id "
      "WHERE c.name = '{category}' "
      "AND o.order_date >= '{period_start}' AND o.order_date < '{period_end}'",
      slots=("category", "period"), holdout=True),

    T("purchase_spend_by_country",
      ("How much have we spent with suppliers in each country?",
       "Supplier spend by country",
       "Purchase order totals per supplier country",
       "Which countries do we buy the most from?"),
      "SELECT s.country, SUM(po.amount) AS total_amount FROM purchase_orders po "
      "JOIN suppliers s ON s.supplier_id = po.supplier_id "
      "GROUP BY s.country ORDER BY total_amount DESC",
      holdout=True),

    T("units_from_warehouse_in_period",
      ("How many units did the {warehouse} ship in {shipping_period_label}?",
       "Units shipped from the {warehouse} during {shipping_period_label}",
       "{warehouse} units sent out in {shipping_period_label}",
       "What did the {warehouse} ship in {shipping_period_label}, in units?"),
      "SELECT SUM(s.units) AS units FROM shipments s "
      "JOIN warehouses w ON w.warehouse_id = s.warehouse_id "
      "WHERE w.name = '{warehouse}' "
      "AND s.shipped_on >= '{shipping_period_start}' AND s.shipped_on < '{shipping_period_end}'",
      slots=("warehouse", "shipping_period"), holdout=True),

    T("returns_by_customer",
      ("Which customers return the most?",
       "Returns per customer",
       "Number of returns by customer",
       "Which customers send the most goods back?"),
      "SELECT c.name, COUNT(*) AS returns FROM returns r "
      "JOIN orders o ON o.order_id = r.order_id "
      "JOIN customers c ON c.customer_id = o.customer_id "
      "GROUP BY c.name ORDER BY returns DESC",
      holdout=True),

    T("tickets_by_region",
      ("How many support tickets came from each region?",
       "Support tickets by region",
       "Ticket count per region",
       "Which regions contact support the most?"),
      "SELECT r.region_name, COUNT(*) AS tickets FROM support_tickets t "
      "JOIN customers c ON c.customer_id = t.customer_id "
      "JOIN regions r ON r.region_id = c.region_id "
      "GROUP BY r.region_name ORDER BY tickets DESC",
      holdout=True),
]

# Two slots at once. These are where the model learns to put a value in a
# WHERE clause rather than to recite a template: the same question shape with
# a different region and a different period has to produce different SQL.
TEMPLATES += [
    T("sales_in_region_in_period",
      ("What were sales in the {region} region in {period_label}?",
       "How much did {region} sell in {period_label}?",
       "Total order amount for {region} in {period_label}",
       "{region} sales for {period_label}",
       "Give me {region}'s total for {period_label}"),
      f"SELECT SUM(o.amount) AS total_amount {SALES_BY_REGION} "
      "WHERE r.region_name = '{region}' "
      "AND o.order_date >= '{period_start}' AND o.order_date < '{period_end}'",
      slots=("region", "period")),

    T("orders_for_customer_in_period",
      ("How many orders did {customer} place in {period_label}?",
       "Order count for {customer} in {period_label}",
       "How often did {customer} order in {period_label}?",
       "Number of {customer} orders in {period_label}",
       "{customer}'s orders during {period_label}"),
      "SELECT COUNT(*) AS orders FROM orders o "
      "JOIN customers c ON c.customer_id = o.customer_id "
      "WHERE c.name = '{customer}' "
      "AND o.order_date >= '{period_start}' AND o.order_date < '{period_end}'",
      slots=("customer", "period")),

    T("spend_for_customer_in_period",
      ("How much did {customer} spend in {period_label}?",
       "Total sales to {customer} in {period_label}",
       "{customer} spent how much in {period_label}?",
       "Order amount for {customer} during {period_label}",
       "What did {customer} buy in {period_label}, in money?"),
      "SELECT SUM(o.amount) AS total_amount FROM orders o "
      "JOIN customers c ON c.customer_id = o.customer_id "
      "WHERE c.name = '{customer}' "
      "AND o.order_date >= '{period_start}' AND o.order_date < '{period_end}'",
      slots=("customer", "period")),

    T("top_customers_in_region",
      ("Who are the top {n} customers in {region}?",
       "The {n} biggest customers in the {region} region",
       "List the top {n} {region} customers by sales",
       "Which {n} customers in {region} spend the most?",
       "Top {n} by sales in {region}"),
      f"SELECT c.name, SUM(o.amount) AS total_amount {SALES_BY_REGION} "
      "WHERE r.region_name = '{region}' "
      "GROUP BY c.name ORDER BY total_amount DESC LIMIT {n}",
      slots=("n", "region")),

    T("orders_over_amount_in_region",
      ("How many orders over {amount} came from {region}?",
       "Count {region} orders above {amount}",
       "Number of orders bigger than {amount} in the {region} region",
       "{region} orders over {amount}",
       "How many {region} orders were larger than {amount}?"),
      f"SELECT COUNT(*) AS orders {SALES_BY_REGION} "
      "WHERE r.region_name = '{region}' AND o.amount > {amount}",
      slots=("amount", "region")),

    T("product_revenue_in_period",
      ("What was the revenue for {product} in {period_label}?",
       "How much did {product} earn in {period_label}?",
       "Revenue from {product} during {period_label}",
       "{product} revenue for {period_label}",
       "Money taken for {product} in {period_label}"),
      "SELECT SUM(oi.qty * oi.unit_price) AS revenue FROM order_items oi "
      "JOIN products p ON p.product_id = oi.product_id "
      "JOIN orders o ON o.order_id = oi.order_id "
      "WHERE p.name = '{product}' "
      "AND o.order_date >= '{period_start}' AND o.order_date < '{period_end}'",
      slots=("product", "period")),

    T("units_for_carrier_in_period",
      ("How many units did {carrier} ship in {shipping_period_label}?",
       "Units shipped by {carrier} during {shipping_period_label}",
       "{carrier}'s units for {shipping_period_label}",
       "Total units {carrier} moved in {shipping_period_label}",
       "How much did {carrier} ship in {shipping_period_label}?"),
      "SELECT SUM(units) AS units FROM shipments WHERE carrier = '{carrier}' "
      "AND shipped_on >= '{shipping_period_start}' AND shipped_on < '{shipping_period_end}'",
      slots=("carrier", "shipping_period")),

    T("shipments_for_carrier_in_period",
      ("How many shipments did {carrier} make in {shipping_period_label}?",
       "Shipment count for {carrier} in {shipping_period_label}",
       "How many times did {carrier} ship during {shipping_period_label}?",
       "{carrier} shipments in {shipping_period_label}",
       "Number of {carrier} shipments for {shipping_period_label}"),
      "SELECT COUNT(*) AS shipments FROM shipments WHERE carrier = '{carrier}' "
      "AND shipped_on >= '{shipping_period_start}' AND shipped_on < '{shipping_period_end}'",
      slots=("carrier", "shipping_period")),

    # The other direction of the sort. A model trained only on "highest"
    # answers "lowest" with DESC, and the answer looks right.
    T("worst_region",
      ("Which region had the lowest total order amount?",
       "Which region sold the least?",
       "Our weakest region by sales?",
       "Which region is at the bottom on sales?",
       "Lowest selling region"),
      f"SELECT r.region_name, SUM(o.amount) AS total_amount {SALES_BY_REGION} "
      "GROUP BY r.region_name ORDER BY total_amount ASC LIMIT 1"),

    # Within 2025: across all months the lowest is always the month still
    # under way, which is a true answer and a useless one.
    T("worst_month",
      ("Which month of 2025 had the lowest sales?",
       "Our worst month in 2025?",
       "Which month in 2025 did we sell the least in?",
       "Weakest month of 2025 by order amount",
       "The 2025 month with the smallest total"),
      "SELECT DATE_TRUNC('month', order_date) AS month, SUM(amount) AS total_amount "
      "FROM orders WHERE order_date >= '2025-01-01' AND order_date < '2026-01-01' "
      "GROUP BY month ORDER BY total_amount ASC LIMIT 1"),

    T("smallest_orders",
      ("What are the {n} smallest orders?",
       "Show the {n} lowest order amounts",
       "List our {n} smallest orders",
       "The {n} cheapest orders",
       "Bottom {n} orders by amount"),
      "SELECT order_id, order_date, amount FROM orders "
      "ORDER BY amount ASC LIMIT {n}",
      slots=("n",)),

    T("cheapest_products",
      ("What are the {n} cheapest products by unit cost?",
       "The {n} lowest unit costs",
       "List the {n} least expensive products",
       "Which {n} products cost the least per unit?",
       "Bottom {n} products by cost"),
      "SELECT name, unit_cost FROM products ORDER BY unit_cost ASC LIMIT {n}",
      slots=("n",)),

    # ---------------------------------------- count versus sum, side by side --
    # The summing twin of customer_with_most_orders, and the counting twin of
    # units_by_carrier (MORE_PHRASINGS explains why they exist).
    T("top_customer_by_value",
      ("Which customer has the highest total order value?",
       "Which customer spent the most with us?",
       "Our biggest customer by order amount",
       "Which customer's orders add up to the most money?",
       "Who is our most valuable customer by sales?",
       "Which customer brought in the most revenue?",
       "Name the customer with the largest order total",
       "Which customer has the highest order value?",
       "Top customer by money spent",
       "Which customer gave us the most business, in money?",
       "Who are we selling the most to, by amount?",
       "Which customer accounts for the largest sales total?",
       "Biggest customer by sales"),
      "SELECT c.name, SUM(o.amount) AS total_amount FROM orders o "
      "JOIN customers c ON c.customer_id = o.customer_id "
      "GROUP BY c.name ORDER BY total_amount DESC LIMIT 1"),

    T("top_carrier_by_shipments",
      ("Which carrier handled the most shipments?",
       "Which carrier made the most shipments?",
       "Which carrier do we ship with most often?",
       "Top carrier by number of shipments",
       "Which carrier has the highest shipment count?",
       "Who carried the most shipments for us?",
       "Name the carrier with the most shipments",
       "Which carrier shipped the most times?",
       "By number of shipments, which carrier is busiest?",
       "Which carrier did we use for the most shipments?",
       "Our most used carrier",
       "Carrier with the largest number of shipments"),
      "SELECT carrier, COUNT(*) AS shipments FROM shipments "
      "GROUP BY carrier ORDER BY shipments DESC LIMIT 1"),

    # ----------------------------------- counting by entity, beside summing --
    # Third run. Each counts rows per entity, and each has a summing twin
    # trained beside it: returned_units_by_product, sales_by_employee,
    # top_employee, spend_by_supplier, top_supplier_by_spend, and -- added
    # here, as shipments_by_carrier had none -- units_per_carrier.
    T("returns_by_product",
      ("How many returns has each product had?",
       "Number of returns per product",
       "Return count by product",
       "Count the returns for every product",
       "Which products have the most returns, by count?",
       "Products ranked by how many returns they have",
       "Tally of returns per product",
       "For each product, how many return records are there?",
       "Show the number of returns each product has",
       "Product by product, how many returns?",
       "How many separate returns came in for each product?",
       "Return records counted per product",
       "Products by number of returns"),
      "SELECT p.name, COUNT(*) AS returns FROM returns r "
      "JOIN products p ON p.product_id = r.product_id "
      "GROUP BY p.name ORDER BY returns DESC"),

    T("orders_by_employee",
      ("How many orders has each salesperson taken?",
       "Number of orders per employee",
       "Order count by sales rep",
       "How many orders did each account manager handle?",
       "Count the orders for each member of the sales team",
       "Which employees took the most orders, by count?",
       "Tally the orders by salesperson",
       "For each employee, how many orders are there?",
       "Show the number of orders each sales rep looked after",
       "Employee by employee, how many orders?",
       "How many orders is each account manager responsible for?",
       "Orders counted per employee",
       "Employees by number of orders"),
      "SELECT e.name, COUNT(*) AS orders FROM orders o "
      "JOIN employees e ON e.employee_id = o.employee_id "
      "GROUP BY e.name ORDER BY orders DESC"),

    T("employee_with_most_orders",
      ("Which employee took the most orders?",
       "Who handled the largest number of orders?",
       "Which sales rep has the most orders, by count?",
       "Which account manager looks after the most orders?",
       "Name the employee with the highest order count",
       "Who on the sales team took the most orders?",
       "Which salesperson has the largest number of orders?",
       "By number of orders, who is our busiest salesperson?",
       "Which employee's order count is highest?",
       "Who processed the most orders for us?",
       "Which member of the sales team has the most orders?",
       "Top sales rep by number of orders",
       "Employee with the most orders"),
      "SELECT e.name, COUNT(*) AS orders FROM orders o "
      "JOIN employees e ON e.employee_id = o.employee_id "
      "GROUP BY e.name ORDER BY orders DESC LIMIT 1"),

    T("purchase_orders_by_supplier",
      ("How many purchase orders have we raised with each supplier?",
       "Number of purchase orders per supplier",
       "Purchase order count by supplier",
       "Count the purchase orders for every supplier",
       "Which suppliers have the most purchase orders, by count?",
       "Tally of purchase orders by supplier",
       "For each supplier, how many purchase orders are there?",
       "Show the number of purchase orders each supplier received",
       "Supplier by supplier, how many purchase orders?",
       "How many orders have we placed with each supplier?",
       "Purchase orders counted per supplier",
       "How many separate purchase orders went to each supplier?",
       "Suppliers by number of purchase orders"),
      "SELECT s.name, COUNT(*) AS purchase_orders FROM purchase_orders po "
      "JOIN suppliers s ON s.supplier_id = po.supplier_id "
      "GROUP BY s.name ORDER BY purchase_orders DESC"),

    T("supplier_with_most_purchase_orders",
      ("Which supplier have we raised the most purchase orders with?",
       "Which supplier has the most purchase orders?",
       "Who do we place the most purchase orders with?",
       "Name the supplier with the highest purchase order count",
       "By number of purchase orders, which supplier is top?",
       "Which supplier receives the largest number of purchase orders?",
       "Which supplier's purchase order count is highest?",
       "Top supplier by number of purchase orders",
       "Who gets the most purchase orders from us?",
       "Which supplier do we send the most purchase orders to?",
       "Which supplier have we ordered from on the most occasions?",
       "Supplier with the most purchase orders, by count",
       "Supplier with the largest number of purchase orders"),
      "SELECT s.name, COUNT(*) AS purchase_orders FROM purchase_orders po "
      "JOIN suppliers s ON s.supplier_id = po.supplier_id "
      "GROUP BY s.name ORDER BY purchase_orders DESC LIMIT 1"),

    T("units_per_carrier",
      ("How many units did each carrier ship?",
       "Units shipped per carrier",
       "Total units by carrier",
       "Sum of units for every carrier",
       "Break units shipped down by carrier",
       "How many units has each carrier moved in total?",
       "Unit totals per carrier",
       "For each carrier, the total units shipped",
       "Carrier by carrier, how many units went out?",
       "Show the units each carrier delivered",
       "List every carrier with its unit total",
       "What quantity of units did each carrier handle?",
       "Carriers by units shipped"),
      "SELECT carrier, SUM(units) AS units FROM shipments "
      "GROUP BY carrier ORDER BY units DESC"),
]


# ------------------------------------------------------------ generation ----

def _fill(text: str, values: dict) -> str:
    flat: dict[str, object] = {}
    for name, value in values.items():
        if isinstance(value, dict):
            for key, inner in value.items():
                flat[f"{name}_{key}"] = inner
        else:
            flat[name] = value
    return text.format(**flat)


def canonical(sql: str) -> str:
    """One shape for every target, exactly as ml/spider_prep.py does it."""
    tree = sqlglot.parse_one(sql, read="postgres")
    return normalize_identifiers(tree, dialect="postgres").sql(dialect="postgres")


def tables_in(sql: str) -> list[str]:
    """The warehouse tables a query reads -- not the names its CTEs define."""
    tree = sqlglot.parse_one(sql, read="postgres")
    defined = {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}
    return sorted({t.name.lower() for t in tree.find_all(exp.Table)
                   if t.name and t.name.lower() not in defined})


def skeleton(sql: str) -> str:
    """The query's shape with every literal masked: two templates that differ
    only in their values have the same skeleton."""
    tree = sqlglot.parse_one(sql, read="postgres")
    for literal in list(tree.find_all(exp.Literal)):
        literal.replace(exp.Literal.string("?"))
    return tree.sql(dialect="postgres")


def combinations(template: Template) -> list[dict]:
    """Slot combinations to try, shuffled by the template's own seed, capped."""
    if not template.slots:
        return [{}]
    rng = random.Random(f"{SEED}:{template.name}")
    pools = [SLOTS[name] for name in template.slots]
    combos = [dict(zip(template.slots, values)) for values in itertools.product(*pools)]
    rng.shuffle(combos)
    return combos[:POOL]


@dataclass
class Pair:
    question: str
    sql: str
    tables: list[str]
    template: str
    split: str
    kind: str                     # trained | new phrasing | new shape
    rows: int = field(default=-1)


def _dev(question: str) -> bool:
    """One pair in DEV_SHARE, by the person's words alone. Each question has
    one SQL, so the words identify the pair; hashing the SQL too meant that
    rewriting every date filter (third run) reshuffled dev, and five of
    September's training pairs fell into it at once."""
    digest = hashlib.sha1(question.encode()).hexdigest()
    return int(digest[:4], 16) % DEV_SHARE == 0


def build(verified: Callable[[str], bool] = lambda sql: True) -> list[Pair]:
    """Every pair, given which SQL statements verified.

    Pure: `verified` says whether a canonical SQL ran and answered something
    (the database's job, in verify()). Each template takes its training pairs
    from its verified combinations, up to the same budget for every shape.
    """
    suggested = {normalise(q) for q in SUGGESTED}
    demo = {normalise(q) for q in DEMO_QUESTIONS}
    pairs: dict[tuple[str, str], Pair] = {}

    def add(question: str, sql: str, template: Template, split: str, kind: str):
        if normalise(question) in suggested:
            return                                    # the guard: never in any split
        if split == "dev" and normalise(question) in demo:
            split = "train"
        # What step 3 does to every question at serving, done here to every
        # training question: the same function, so they cannot differ.
        question = dates.annotate(question)
        pairs.setdefault((question, sql), Pair(
            question=question, sql=sql, tables=tables_in(sql),
            template=template.name, split=split, kind=kind))

    for template in TEMPLATES:
        questions = wordings(template)
        rows = [(values, canonical(_fill(template.sql, values)))
                for values in combinations(template)]
        rows = [(values, sql) for values, sql in rows if verified(sql)]

        if template.holdout:
            budget = HELDOUT_BUDGET
            for index, (values, sql) in enumerate(rows):
                if template.slots:
                    asked = [questions[index % len(questions)]]
                else:
                    asked = list(questions)
                for question in asked:
                    if budget <= 0:
                        break
                    add(_fill(question, values), sql, template, "test", "new shape")
                    budget -= 1
            continue

        *trained, tested = questions
        if not template.slots:
            for question in trained:
                question = _fill(question, rows[0][0]) if rows else question
                if rows:
                    sql = rows[0][1]
                    add(question, sql, template,
                        "dev" if _dev(question) else "train", "trained")
            if rows:
                add(tested, rows[0][1], template, "test", "new phrasing")
            continue

        # Combinations first, then the same combinations with the next wording,
        # so a shape with five regions still reaches the budget and a shape
        # with forty customers does not exceed it.
        # Period names drawn evenly (by_period_name); the test combinations
        # below keep the original order, so the test split does not move.
        options = [(values, sql, trained[(index + turn) % len(trained)])
                   for turn in range(len(trained))
                   for index, (values, sql) in enumerate(
                       by_period_name(rows, template.name))]
        # A demo question is generated whatever the rotation would have picked.
        options.sort(key=lambda o: normalise(_fill(o[2], o[0])) not in demo)
        # A month or quarter the seed covers in fewer years takes the next
        # wordings too (period_extras), and they count against the budget.
        spent = 0
        for values, sql, wording in options:
            if spent >= TRAIN_BUDGET:
                break
            first = trained.index(wording)
            extra = min(period_extras(values), len(trained) - 1)
            for turn in range(1 + extra):
                if spent >= TRAIN_BUDGET:
                    break
                question = _fill(trained[(first + turn) % len(trained)], values)
                add(question, sql, template,
                    "dev" if _dev(question) else "train", "trained")
                spent += 1
        for values, sql in rows[:TEST_COMBOS]:
            add(_fill(tested, values), sql, template, "test", "new phrasing")

    return _one_sql_per_question(list(pairs.values()))


def _one_sql_per_question(pairs: list[Pair]) -> list[Pair]:
    """A question that two templates word identically but answer differently
    teaches the model nothing but noise: drop every copy."""
    answers: dict[str, set[str]] = defaultdict(set)
    for pair in pairs:
        answers[normalise(pair.question)].add(pair.sql)
    return [p for p in pairs if len(answers[normalise(p.question)]) == 1]


_HALF_OPEN = re.compile(r"([\w.]+) >= '(\d{4}-\d{2}-\d{2})' AND \1 < '(\d{4}-\d{2}-\d{2})'")
_UNDATED_WORDING = "the week of 16 March 2025"     # a full date: dates.py leaves it


def date_mismatch(question: str, sql: str) -> str | None:
    """Why a pair's dates disagree, or None. Every date range the SQL filters
    on must be written in its question, exactly; a question may carry a range
    its SQL does not use as dates (a sales target is stored by year and
    quarter), but never the reverse. One wording is exempt: a full date,
    which the resolver deliberately leaves as typed."""
    if "BETWEEN" in sql.upper() and re.search(r"'\d{4}-\d{2}-\d{2}'", sql):
        return "a date filter not written as >= start AND < end"
    if _UNDATED_WORDING in question:
        return None
    written = set(dates.ranges(question))
    for _column, start, end in _HALF_OPEN.findall(sql):
        if (start, end) not in written:
            return f"the SQL's range {start}..{end} is not in the question"
    in_question = {day for pair in written for day in pair}
    loose = set(re.findall(r"'(\d{4}-\d{2}-\d{2})'", sql)) - in_question
    if loose:
        return f"the SQL's dates {sorted(loose)} are not in the question"
    return None


def check(pairs: list[Pair]) -> None:
    """Refuse to write a training split that breaks a rule of step 2."""
    suggested = {normalise(q) for q in SUGGESTED}
    held_out = {t.name for t in TEMPLATES if t.holdout}
    for pair in pairs:
        problem = date_mismatch(pair.question, pair.sql)
        if problem:
            raise SystemExit(f"{problem}: {pair.question!r} / {pair.sql}")
        if pair.split in ("train", "dev"):
            if normalise(dates.strip(pair.question)) in suggested:
                raise SystemExit(f"a suggested question of §11.4 is in {pair.split}: "
                                 f"{pair.question!r}")
            if pair.template in held_out:
                raise SystemExit(f"held-out template {pair.template} is in {pair.split}")
        lowered = pair.question.lower()
        if any(word in lowered for word in FORBIDDEN_WORDS):
            raise SystemExit(f"forbidden word in {pair.question!r}")


# ---------------------------------------------------------- verification ----

def warehouse_dsn() -> str:
    """The read-only role, against the seeded warehouse.

    Verification runs as speakql_ro like everything else on the read path: a
    pair that only works with more privilege than the product has is not a
    pair the product can answer.
    """
    dsn = os.environ.get("SYNTH_DSN") or os.environ.get("RO_DSN", "")
    if not dsn:
        env = BACKEND / ".env"
        if env.exists():
            for line in env.read_text(encoding="utf-8").splitlines():
                if line.startswith("RO_DSN="):
                    dsn = line.split("=", 1)[1].strip()
    if not dsn:
        raise SystemExit("set RO_DSN (or SYNTH_DSN) to the seeded warehouse")
    return dsn


def answered(rows: list[tuple]) -> bool:
    """Did the query answer something? No rows, a row of NULLs and a single
    row of zeros all answer nothing: a wrong query returns them as readily."""
    if not rows:
        return False
    if all(all(value is None for value in row) for row in rows):
        return False
    if len(rows) == 1 and all(value in (None, 0) for value in rows[0]):
        return False
    return True


def verify(sqls: list[str]) -> dict[str, tuple[bool, int, str]]:
    """Run every distinct statement once: {sql: (kept, rows, reason)}."""
    from sqlalchemy import create_engine, text  # noqa: PLC0415

    engine = create_engine(warehouse_dsn(), future=True)
    allow_empty = {canonical(_fill(t.sql, v)) for t in TEMPLATES if t.allow_empty
                   for v in combinations(t)}
    results: dict[str, tuple[bool, int, str]] = {}
    with engine.connect() as conn:
        for sql in sqls:
            try:
                rows = [tuple(r) for r in conn.execute(text(sql)).fetchmany(5)]
            except Exception as exc:  # noqa: BLE001 - the point is to catch these
                conn.rollback()
                results[sql] = (False, 0, str(exc).splitlines()[0][:120])
                continue
            if answered(rows) or sql in allow_empty:
                results[sql] = (True, len(rows), "")
            else:
                results[sql] = (False, len(rows), "answers nothing")
    engine.dispose()
    return results


def main() -> None:
    sqls = sorted({canonical(_fill(t.sql, v)) for t in TEMPLATES for v in combinations(t)})
    print(f"{len(sqls)} distinct statements from {len(TEMPLATES)} templates")
    results = verify(sqls)
    failed = [(sql, reason) for sql, (kept, _, reason) in results.items()
              if not kept and reason != "answers nothing"]
    for sql, reason in failed[:10]:
        print(f"  ERROR {reason}: {sql[:100]}")

    pairs = build(lambda sql: results[sql][0])
    for pair in pairs:
        pair.rows = results[pair.sql][1]
    check(pairs)

    by_template: dict[str, Counter] = defaultdict(Counter)
    for pair in pairs:
        by_template[pair.template][pair.split] += 1
    for template in TEMPLATES:
        tried = combinations(template)
        kept = sum(results[canonical(_fill(template.sql, v))][0] for v in tried)
        c = by_template[template.name]
        flag = "  <- nothing kept" if not c else ""
        print(f"  {template.name:<34} verified {kept:>3}/{len(tried):<3} "
              f"train {c['train']:>3} dev {c['dev']:>2} test {c['test']:>2}{flag}")

    for split in ("train", "dev", "test"):
        rows = [p for p in pairs if p.split == split]
        count = write_jsonl(SYNTH / f"{split}.jsonl", [
            {"question": p.question, "sql": p.sql, "tables": p.tables,
             "template": p.template, "kind": p.kind, "rows": p.rows}
            for p in rows
        ])
        kinds = dict(Counter(p.kind for p in rows))
        print(f"{split}: {count} pairs {kinds}")
    if failed:
        raise SystemExit(f"{len(failed)} statements failed to run; fix the templates")


if __name__ == "__main__":
    main()
