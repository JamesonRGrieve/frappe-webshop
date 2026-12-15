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
and each submitted renewal invoice of a webshop subscription gets a draft Delivery Note to the order's address by
ERPNext's own Sales Invoice → Delivery Note mapping (``deliver_renewal``), so billing stays single and stock moves
natively. Cancelling the order cancels its subscriptions. v1 limit: a plan line carries no product options (#9) and
isn't part of a composite (#10), since ERPNext renews the plan's item at the plan's rate."""

import datetime
from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

import frappe
from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_delivery_note
from erpnext.accounts.doctype.subscription_plan.subscription_plan import get_plan_rate
from frappe import _
from frappe.utils.data import add_days, add_months, add_years, cint, flt, fmt_money, getdate
from webshop.webshop.composites.fields import COMPOSITE_ID
from webshop.webshop.product_options.options import line_choices, website_item_of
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


def check_line(doc: PlanDocument, row: "PlanLine") -> None:
	"""A plan line's plan fits it: the plan's item, the document's currency, no options and no composite."""
	selling_plan = row.webshop_selling_plan
	plan = subscription_plan(selling_plan or "")
	label = _("Row #{0}").format(row.idx)
	if not plan:
		frappe.throw(_("{0}: selling plan {1} has no Subscription Plan.").format(label, selling_plan))
	if plan.item != row.item_code:
		message = _("{0}: selling plan {1} is not for {2}.")
		frappe.throw(message.format(label, selling_plan, row.item_code))
	if doc.currency and plan.currency != doc.currency:
		message = _("{0}: selling plan {1} is billed in {2}, not {3}.")
		frappe.throw(message.format(label, selling_plan, plan.currency, doc.currency))
	if line_choices(row) or row.get(COMPOSITE_ID):
		message = _("{0}: a subscription can't carry options or be part of a composite product.")
		frappe.throw(message.format(label))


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
		precision = row.precision("price_list_rate")
		rate = flt(plan_rate(row.webshop_selling_plan, customer, start), precision)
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
	"""The cart line ``line`` bought on ``selling_plan`` (one the item offers), or once (empty). Its cart's name."""
	quotation = cast("Quotation", cart._get_cart_quotation())
	row = next((cast("PlanLine", row) for row in quotation.items if row.name == line), None)
	if not row:
		frappe.throw(_("That item is no longer in the cart."))
	if selling_plan and selling_plan not in {plan.name for plan in offered_plans(row.item_code)}:
		frappe.throw(_("{0} can't be bought on that plan.").format(row.item_name))
	row.webshop_selling_plan = selling_plan or None
	# every line re-priced from the price list; plan lines by before_validate on save
	cart.apply_cart_settings(quotation=quotation)
	quotation.flags.ignore_permissions = True
	quotation.payment_schedule = []
	with cart.system_permissions():
		quotation.save()
	return {"name": str(quotation.name)}


def start_subscriptions(doc: "Document", _method: str | None = None) -> None:
	"""Sales Order ``on_submit``: each plan line starts an ERPNext Subscription one interval after the order date
	(the order paid the first period), renewed and invoiced by ERPNext."""
	order = cast("PlanDocument", doc)
	for row in order.items:
		if not row.webshop_selling_plan or row.webshop_subscription:
			continue
		plan = cast("Plan", subscription_plan(row.webshop_selling_plan))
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
				"plans": [{"plan": plan.name, "qty": row.qty}],
				SUBSCRIPTION_ORDER: order.name,
			}
		)
		subscription.flags.ignore_permissions = True
		subscription.insert()
		row.db_set("webshop_subscription", subscription.name)


def cancel_subscriptions(doc: "Document", _method: str | None = None) -> None:
	"""Sales Order ``on_cancel``: the subscriptions it started are cancelled."""
	filters = {SUBSCRIPTION_ORDER: doc.name, "status": ["!=", "Cancelled"]}
	for name in frappe.get_all("Subscription", filters=filters, pluck="name"):
		subscription: Subscription = cast("Subscription", frappe.get_doc("Subscription", name))
		subscription.flags.ignore_permissions = True
		subscription.cancel_subscription()


def deliver_renewal(doc: "Document", _method: str | None = None) -> str | None:
	"""Sales Invoice ``on_submit``: a renewal invoice of a webshop subscription gets a draft Delivery Note to the
	order's address by ERPNext's own mapping, each line from the order line's warehouse (None if nothing to ship)."""
	invoice = cast("SalesInvoice", doc)
	if invoice.is_return or not invoice.subscription:
		return None
	order_name = frappe.db.get_value("Subscription", invoice.subscription, SUBSCRIPTION_ORDER)
	if not order_name:
		return None
	if not any(frappe.get_cached_value("Item", row.item_code, "is_stock_item") for row in invoice.items):
		return None
	order = frappe.get_doc("Sales Order", str(order_name))
	warehouses = {row.item_code: row.warehouse for row in order.items if row.warehouse}
	note = cast("DeliveryNote", make_delivery_note(invoice.name))
	for field in ("shipping_address_name", "shipping_address", "customer_address", "address_display"):
		if order.get(field):
			note.set(field, order.get(field))
	for row in note.items:
		row.warehouse = row.warehouse or warehouses.get(row.item_code)
	note.flags.ignore_permissions = True
	note.insert()
	return note.name
