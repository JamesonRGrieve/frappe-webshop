# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (subscriptions, issue #11): a product bought on a Webshop Selling Plan, renewed by ERPNext's Subscription.

A Website Item lists the Webshop Selling Plans (``selling_plans``) it may be bought on; each plan is an ERPNext
Subscription Plan (its item, interval and price) with a customer-facing label. The product page lists them
(``templates/includes/selling_plans.html``, Jinja ``webshop_selling_plans``); the cart line picks one
(``templates/includes/cart/selling_plan.html``, ``public/js/selling_plans.js`` → ``set_line_plan``). A line with a
plan (``webshop_selling_plan``) is priced at the plan's rate for one period (``before_validate``, put back in
``validate`` if a pricing rule replaced it).

FDM rulings (2026-12-14): the order pays the first period, so on the Sales Order's submit each plan line starts an
ERPNext Subscription one interval after the order date (``start_subscriptions``; the line keeps it in
``webshop_subscription``, the Subscription its order in ``webshop_sales_order``); renewals are ERPNext's own invoices,
and each submitted renewal invoice of a webshop subscription gets a Delivery Note to the order's address by
ERPNext's own Sales Invoice → Delivery Note mapping (``deliver_renewal``), so billing stays single and stock moves
natively. Cancelling the order cancels its subscriptions.

FDM rulings (2026-12-15) lifting v1's limits:

* **Options (#9) on a plan line**: the line is priced at the plan's rate plus its options' surcharge on that rate.
  ERPNext renews a Subscription Plan's item at the plan's price, so the Subscription gets a second plan row for the
  surcharge: a Subscription Plan of the ``SURCHARGE_ITEM`` service Item at that rate, found again by item, rate,
  currency and interval and made on demand (``rate_plan``).
* **A composite (#10) on a plan**: the composite's own Item lists the selling plans; the cart's composite row picks
  one for all of its lines (``set_line_plan``). Each part keeps its own price, and its Subscription has one plan row
  per part, each a Subscription Plan of that part at the rate paid, found again or made the same way.
* **Renewal delivery**: the Delivery Note is submitted when every stock line's quantity is in its warehouse; else it
  stays a draft and a ToDo for the Stock User role names the short lines (``deliver_renewal``)."""

import datetime
from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

import frappe
from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_delivery_note
from erpnext.accounts.doctype.subscription_plan.subscription_plan import get_plan_rate
from frappe import _
from frappe.utils.data import add_days, add_months, add_years, cint, flt, fmt_money, getdate
from webshop.webshop.composites.fields import COMPOSITE_ID, COMPOSITE_ITEM
from webshop.webshop.product_options.options import line_choices, unit_modifier, website_item_of
from webshop.webshop.shopping_cart import cart
from webshop.webshop.subscriptions.fields import SELLING_PLANS, SUBSCRIPTION_ORDER

if TYPE_CHECKING:
	from erpnext.accounts.doctype.sales_invoice.sales_invoice import SalesInvoice
	from erpnext.accounts.doctype.subscription.subscription import Subscription
	from erpnext.selling.doctype.quotation.quotation import Quotation
	from erpnext.stock.doctype.delivery_note.delivery_note import DeliveryNote
	from frappe.model.document import Document
	from webshop.webshop.doctype.webshop_selling_plan.webshop_selling_plan import WebshopSellingPlan
	from webshop.webshop.subscriptions.fields import PlanDocument, PlanLine

SUBSCRIPTION_PLAN_FIELDS = ["name", "item", "currency", "billing_interval", "billing_interval_count"]
# The non-stock service Item a plan line's options surcharge renews as (made on demand).
SURCHARGE_ITEM = "Webshop Options Surcharge"
# Who is asked to deliver a renewal whose stock is short.
STOCK_ROLE = "Stock User"
RENEWAL_SAVEPOINT = "webshop_renewal_delivery"


@dataclass(frozen=True)
class Plan:
	"""An ERPNext Subscription Plan, as a selling plan prices and renews by it."""

	name: str
	item: str | None = None
	currency: str | None = None
	billing_interval: str | None = None
	billing_interval_count: int = 0


@dataclass(frozen=True)
class ShownPlan:
	"""A selling plan, as the product page lists it."""

	name: str
	label: str
	description: str | None
	price: str


def offered_plans(item_code: str) -> list[WebshopSellingPlan]:
	"""The enabled Webshop Selling Plans ``item_code``'s Website Item lists for that very item, in its order."""
	web_item = website_item_of(item_code)
	if not web_item:
		return []
	names = frappe.get_all(
		"Website Item Selling Plan",
		filters={"parent": web_item, "parenttype": "Website Item", "parentfield": SELLING_PLANS},
		pluck="selling_plan",
		order_by="idx",
	)
	plans = [
		cast("WebshopSellingPlan", frappe.get_cached_doc("Webshop Selling Plan", str(name))) for name in names
	]
	return [plan for plan in plans if plan.enabled and plan.item == item_code]


def subscription_plan(selling_plan: str) -> Plan | None:
	"""The ERPNext Subscription Plan behind ``selling_plan`` (a name)."""
	name = frappe.get_cached_value("Webshop Selling Plan", selling_plan, "subscription_plan")
	row = frappe.db.get_value("Subscription Plan", name, SUBSCRIPTION_PLAN_FIELDS, as_dict=True)
	return (
		Plan(
			name=str(row["name"]),
			item=cast("str | None", row["item"]),
			currency=cast("str | None", row["currency"]),
			billing_interval=cast("str | None", row["billing_interval"]),
			billing_interval_count=cint(cast("int | None", row["billing_interval_count"])),
		)
		if row
		else None
	)


def next_start(start: datetime.date, plan: Plan) -> datetime.date:
	"""The start of the period after the one starting on ``start``, for ``plan``'s interval."""
	count = plan.billing_interval_count or 1
	if plan.billing_interval == "Day":
		return add_days(start, count)
	if plan.billing_interval == "Week":
		return add_days(start, 7 * count)
	if plan.billing_interval == "Year":
		return add_years(start, count)
	return add_months(start, count)


def plan_rate(selling_plan: str, customer: str | None = None, start: datetime.date | None = None) -> float:
	"""The rate of one unit for one period of ``selling_plan`` starting ``start`` (today), by ERPNext's own
	``get_plan_rate`` (read as the system: website users can't read Subscription Plans)."""
	plan = cast("Plan", subscription_plan(selling_plan))  # a selling plan's Subscription Plan is mandatory
	begins = start or getdate()
	end = add_days(next_start(begins, plan), -1)
	with cart.system_permissions():
		return flt(cast("float | None", get_plan_rate(plan.name, 1, customer, begins, end)))


def webshop_selling_plans(item_code: str) -> list[ShownPlan]:
	"""Jinja (the product page): the plans ``item_code`` may be bought on, each with its label, description and
	formatted price per period."""
	return [
		ShownPlan(
			name=str(plan.name),
			label=plan.label,
			description=plan.description,
			price=fmt_money(plan_rate(str(plan.name)), currency=plan.currency),
		)
		for plan in offered_plans(item_code)
	]


def plan_item(row: "PlanLine") -> str:
	"""The item whose selling plans apply to ``row``: a composite's own Item for its parts, else the line's."""
	composite = row.get(COMPOSITE_ITEM)
	if row.get(COMPOSITE_ID) and composite:
		return str(frappe.db.get_value("Website Item", str(composite), "item_code") or row.item_code)
	return row.item_code


def webshop_plan_item(row: "PlanLine") -> str:
	"""Jinja (the cart's plan select): ``plan_item``."""
	return plan_item(row)


def check_line(doc: PlanDocument, row: "PlanLine") -> None:
	"""A plan line's plan fits it: the plan's item (a composite's own, for its parts), the document's currency, and
	every line of a composite on the same plan."""
	selling_plan = row.webshop_selling_plan
	plan = subscription_plan(selling_plan or "")
	label = _("Row #{0}").format(row.idx)
	if not plan:
		frappe.throw(_("{0}: selling plan {1} has no Subscription Plan.").format(label, selling_plan))
	item_code = plan_item(row)
	if plan.item != item_code:
		message = _("{0}: selling plan {1} is not for {2}.")
		frappe.throw(message.format(label, selling_plan, item_code))
	if doc.currency and plan.currency != doc.currency:
		message = _("{0}: selling plan {1} is billed in {2}, not {3}.")
		frappe.throw(message.format(label, selling_plan, plan.currency, doc.currency))
	composite_id = row.get(COMPOSITE_ID)
	parts = [line for line in doc.items if composite_id and line.get(COMPOSITE_ID) == composite_id]
	if any(line.webshop_selling_plan != selling_plan for line in parts):
		frappe.throw(_("{0}: every part of a composite product is on the same plan.").format(label))


def document_date(doc: PlanDocument) -> datetime.date | None:
	"""``doc``'s date: a Quotation's or Sales Order's transaction date, a Sales Invoice's posting date."""
	dated = doc.get("transaction_date") or doc.get("posting_date")
	return getdate(cast("str | datetime.date", dated)) if dated else None


def price_lines(doc: PlanDocument) -> bool:
	"""Each plan line priced at its plan's rate for one period (its Price List Rate; the rate recalculated). Whether
	a rate changed."""
	changed = False
	quoted = doc.get("party_name") if doc.get("quotation_to") == "Customer" else None
	party = doc.get("customer") or quoted
	customer = str(party) if party else None
	start = document_date(doc)
	for row in doc.items:
		if not row.webshop_selling_plan:
			continue
		check_line(doc, row)
		if row.get(COMPOSITE_ID):
			continue  # a part keeps its own price, and renews at it
		precision = row.precision("price_list_rate")
		base = flt(plan_rate(row.webshop_selling_plan, customer, start), precision)
		choices = line_choices(row)
		surcharge = flt(unit_modifier(choices, base), precision) if choices else 0.0
		rate = flt(base + surcharge, precision)
		if choices:
			row.webshop_options_base_rate = base
			row.webshop_options_rate = surcharge
		if flt(row.price_list_rate, precision) == rate:
			continue
		row.price_list_rate = rate
		row.rate = 0
		changed = True
	return changed


def before_validate(doc: "Document", _method: str | None = None) -> None:
	"""Quotation, Sales Order and Sales Invoice ``before_validate``: plan lines priced before ERPNext prices them."""
	price_lines(cast("PlanDocument", doc))


def validate(doc: "Document", _method: str | None = None) -> None:
	"""Quotation, Sales Order and Sales Invoice ``validate``: a pricing rule that set a plan line's price list rate
	is undone, and the totals recalculated."""
	selling = cast("PlanDocument", doc)
	if price_lines(selling):
		selling.calculate_taxes_and_totals()


@frappe.whitelist(methods=["POST"])
def set_line_plan(line: str, selling_plan: str | None = None) -> dict[str, str]:
	"""The cart line ``line`` bought on ``selling_plan`` (one its item offers; for a composite's line, one the
	composite offers, set on all of its lines), or once (empty). Its cart's name."""
	quotation = cart._get_cart_quotation()
	selling = cast("PlanDocument", quotation)
	row = next((row for row in selling.items if row.name == line), None)
	if not row:
		frappe.throw(_("That item is no longer in the cart."))
	if selling_plan and selling_plan not in {plan.name for plan in offered_plans(plan_item(row))}:
		frappe.throw(_("{0} can't be bought on that plan.").format(row.item_name))
	composite_id = row.get(COMPOSITE_ID)
	lines = [
		other
		for other in selling.items
		if other.name == line or (composite_id and other.get(COMPOSITE_ID) == composite_id)
	]
	for other in lines:
		other.webshop_selling_plan = selling_plan or None
	# every line re-priced from the price list; plan lines by before_validate on save
	cart.apply_cart_settings(quotation=quotation)
	quotation.flags.ignore_permissions = True
	quotation.payment_schedule = []
	with cart.system_permissions():
		quotation.save()
	return {"name": str(quotation.name)}


def start_subscriptions(doc: "Document", _method: str | None = None) -> None:
	"""Sales Order ``on_submit``: each plan line (each composite on a plan) starts an ERPNext Subscription one
	interval after the order date (the order paid the first period), renewed and invoiced by ERPNext. A line's
	options surcharge and a composite's parts renew as plan rows of their own (``subscription_rows``)."""
	order = cast("PlanDocument", doc)
	started: dict[str, str] = {}  # composite → its Subscription
	for row in order.items:
		if not row.webshop_selling_plan or row.webshop_subscription:
			continue
		composite_id = cast("str | None", row.get(COMPOSITE_ID))
		if composite_id and composite_id in started:
			row.db_set("webshop_subscription", started[composite_id])
			continue
		plan = cast("Plan", subscription_plan(row.webshop_selling_plan))
		parts = [line for line in order.items if composite_id and line.get(COMPOSITE_ID) == composite_id]
		lines = parts or [row]
		subscription = frappe.get_doc(
			{
				"doctype": "Subscription",
				"party_type": "Customer",
				"party": order.get("customer"),
				"company": order.company,
				"start_date": next_start(cast("datetime.date", document_date(order)), plan),
				"generate_invoice_at": "Beginning of the current subscription period",
				"submit_invoice": 1,
				"sales_tax_template": order.get("taxes_and_charges"),
				"plans": subscription_rows(plan, lines, order.currency),
				SUBSCRIPTION_ORDER: order.name,
			}
		)
		subscription.flags.ignore_permissions = True
		subscription.insert()
		row.db_set("webshop_subscription", subscription.name)
		if composite_id:
			started[composite_id] = str(subscription.name)


def subscription_rows(plan: Plan, lines: "list[PlanLine]", currency: str) -> list[dict[str, object]]:
	"""The Subscription's plan rows for ``lines`` bought on ``plan``: a plain line renews on the plan itself, plus a
	row for its options' surcharge; a composite's parts each on a plan of that part at the rate paid."""
	if len(lines) == 1 and not lines[0].get(COMPOSITE_ID):
		row = lines[0]
		rows: list[dict[str, object]] = [{"plan": plan.name, "qty": row.qty}]
		surcharge = flt(row.webshop_options_rate)
		if surcharge:
			surcharge_plan = rate_plan(surcharge_item(row.item_code), surcharge, plan, currency)
			rows.append({"plan": surcharge_plan, "qty": row.qty})
		return rows
	return [
		{"plan": rate_plan(line.item_code, flt(line.rate), plan, currency), "qty": line.qty} for line in lines
	]


def rate_plan(item_code: str, rate: float, plan: Plan, currency: str) -> str:
	"""The Subscription Plan billing ``item_code`` at a fixed ``rate`` in ``currency`` on ``plan``'s interval: found
	again by those, else made (once per item and rate)."""
	fields = {
		"item": item_code,
		"price_determination": "Fixed Rate",
		"cost": rate,
		"currency": currency,
		"billing_interval": plan.billing_interval or "Month",
		"billing_interval_count": plan.billing_interval_count or 1,
	}
	found = frappe.db.get_value("Subscription Plan", fields, "name")
	if found:
		return str(found)
	made = frappe.get_doc(
		{"doctype": "Subscription Plan", "plan_name": f"Webshop {frappe.generate_hash(length=10)}", **fields}
	)
	made.flags.ignore_permissions = True
	made.insert()
	return str(made.name)


def surcharge_item(like: str) -> str:
	"""The non-stock service Item an options surcharge renews as (made on demand, in ``like``'s group and UOM)."""
	if not frappe.db.exists("Item", SURCHARGE_ITEM):
		group, uom = cast(
			"tuple[str, str]", frappe.get_cached_value("Item", like, ["item_group", "stock_uom"])
		)
		item = frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": SURCHARGE_ITEM,
				"item_name": SURCHARGE_ITEM,
				"item_group": group,
				"stock_uom": uom,
				"is_stock_item": 0,
				"is_sales_item": 1,
				"description": "The product options of a webshop subscription, renewed with it.",
			}
		)
		item.flags.ignore_permissions = True
		item.insert()
	return SURCHARGE_ITEM


def cancel_subscriptions(doc: "Document", _method: str | None = None) -> None:
	"""Sales Order ``on_cancel``: the subscriptions it started are cancelled."""
	filters = {SUBSCRIPTION_ORDER: doc.name, "status": ["!=", "Cancelled"]}
	for name in frappe.get_all("Subscription", filters=filters, pluck="name"):
		subscription: Subscription = cast("Subscription", frappe.get_doc("Subscription", name))
		subscription.flags.ignore_permissions = True
		subscription.cancel_subscription()


def deliver_renewal(doc: "Document", _method: str | None = None) -> str | None:
	"""Sales Invoice ``on_submit``: a renewal invoice of a webshop subscription gets a Delivery Note to the order's
	address by ERPNext's own mapping, each line from the order line's warehouse (None if nothing to ship). It is
	submitted when the stock is there; else it stays a draft and the Stock User role gets a ToDo naming the short
	lines."""
	invoice = cast("SalesInvoice", doc)
	if invoice.is_return or not invoice.subscription:
		return None
	order_name = frappe.db.get_value("Subscription", invoice.subscription, SUBSCRIPTION_ORDER)
	if not order_name:
		return None
	if not any(is_stock_item(row.item_code) for row in invoice.items):
		return None
	order = frappe.get_doc("Sales Order", str(order_name))
	warehouses = {row.item_code: row.warehouse for row in cast("PlanDocument", order).items if row.warehouse}
	note = cast("DeliveryNote", make_delivery_note(invoice.name))
	for field in ("shipping_address_name", "shipping_address", "customer_address", "address_display"):
		if order.get(field):
			note.set(field, order.get(field))
	for row in note.items:
		row.warehouse = row.warehouse or warehouses.get(row.item_code)
	note.flags.ignore_permissions = True
	note.insert()
	short = short_lines(note)
	failed = None if short else submit_note(note)
	if short or failed:
		ask_stock_users(note, short or [cast("str", failed)])
	return note.name


def is_stock_item(item_code: str) -> bool:
	return bool(frappe.db.get_value("Item", item_code, "is_stock_item", cache=True))


def submit_note(note: DeliveryNote) -> str | None:
	"""Submits ``note``; on a refusal (a serial or batch to pick, a stock check of ERPNext's) only that is undone and
	the reason returned, so the renewal invoice still submits."""
	frappe.db.savepoint(RENEWAL_SAVEPOINT)
	try:
		note.submit()
	except frappe.ValidationError as refused:
		frappe.db.rollback(save_point=RENEWAL_SAVEPOINT)
		return str(refused)
	return None


def short_lines(note: DeliveryNote) -> list[str]:
	"""Each stock line of ``note`` whose warehouse doesn't hold its quantity (lines of one item and warehouse
	counted together), as "item (warehouse): needed, held"."""
	needed: dict[tuple[str, str], float] = {}
	for row in note.items:
		if is_stock_item(row.item_code):
			key = (row.item_code, str(row.warehouse or ""))
			needed[key] = needed.get(key, 0.0) + flt(row.stock_qty or row.qty)
	short: list[str] = []
	for (item_code, warehouse), qty in needed.items():
		bin_filters = {"item_code": item_code, "warehouse": warehouse}
		held = float(cast("float | None", frappe.db.get_value("Bin", bin_filters, "actual_qty")) or 0)
		if held < qty:
			short.append(_("{0} ({1}): {2} needed, {3} held").format(item_code, warehouse or "-", qty, held))
	return short


def ask_stock_users(note: DeliveryNote, short: list[str]) -> None:
	"""A ToDo for the Stock User role: ``note`` stays a draft, for the reasons ``short`` (its short lines, or the
	refusal of its submit)."""
	description = _("Renewal Delivery Note {0} is a draft: {1}.").format(note.name, "; ".join(short))
	todo = frappe.get_doc(
		{
			"doctype": "ToDo",
			"role": STOCK_ROLE,
			"reference_type": "Delivery Note",
			"reference_name": note.name,
			"description": description,
		}
	)
	todo.flags.ignore_permissions = True
	todo.insert()
