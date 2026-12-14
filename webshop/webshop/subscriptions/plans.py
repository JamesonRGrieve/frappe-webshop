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

import frappe
from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_delivery_note
from erpnext.accounts.doctype.subscription_plan.subscription_plan import get_plan_rate
from frappe import _
from frappe.utils import add_days, add_months, add_years, cint, flt, fmt_money, getdate, nowdate
from webshop.webshop.composites.fields import COMPOSITE_ID
from webshop.webshop.product_options.options import line_choices, website_item_of
from webshop.webshop.shopping_cart import cart
from webshop.webshop.subscriptions.fields import (
	LINE_PLAN,
	LINE_SUBSCRIPTION,
	SELLING_PLANS,
	SUBSCRIPTION_ORDER,
)

SUBSCRIPTION_PLAN_FIELDS = ["name", "item", "currency", "billing_interval", "billing_interval_count"]


def offered_plans(item_code):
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
	plans = [frappe.get_cached_doc("Webshop Selling Plan", name) for name in names]
	return [plan for plan in plans if plan.enabled and plan.item == item_code]


def subscription_plan(selling_plan):
	"""The ERPNext Subscription Plan behind ``selling_plan`` (a name), as a dict."""
	name = frappe.get_cached_value("Webshop Selling Plan", selling_plan, "subscription_plan")
	return frappe.db.get_value("Subscription Plan", name, SUBSCRIPTION_PLAN_FIELDS, as_dict=True)


def next_start(start, plan):
	"""The start of the period after the one starting on ``start``, for ``plan``'s interval."""
	count = cint(plan.billing_interval_count) or 1
	if plan.billing_interval == "Day":
		return add_days(start, count)
	if plan.billing_interval == "Week":
		return add_days(start, 7 * count)
	if plan.billing_interval == "Year":
		return add_years(start, count)
	return add_months(start, count)


def plan_rate(selling_plan, customer=None, start=None):
	"""The rate of one unit for one period of ``selling_plan`` starting ``start`` (today), by ERPNext's own
	``get_plan_rate`` (read as the system: website users can't read Subscription Plans)."""
	plan = subscription_plan(selling_plan)
	start = getdate(start or nowdate())
	end = add_days(next_start(start, plan), -1)
	with cart.system_permissions():
		return flt(get_plan_rate(plan.name, 1, customer, start, end))


def webshop_selling_plans(item_code):
	"""Jinja (the product page): the plans ``item_code`` may be bought on, each with its label, description and
	formatted price per period."""
	return [
		frappe._dict(
			name=plan.name,
			label=plan.label,
			description=plan.description,
			price=fmt_money(plan_rate(plan.name), currency=plan.currency),
		)
		for plan in offered_plans(item_code)
	]


def check_line(doc, row):
	"""A plan line's plan fits it: the plan's item, the document's currency, no options and no composite."""
	plan = subscription_plan(row.get(LINE_PLAN))
	label = _("Row #{0}").format(row.idx)
	if not plan:
		frappe.throw(_("{0}: selling plan {1} has no Subscription Plan.").format(label, row.get(LINE_PLAN)))
	if plan.item != row.item_code:
		message = _("{0}: selling plan {1} is not for {2}.")
		frappe.throw(message.format(label, row.get(LINE_PLAN), row.item_code))
	if doc.get("currency") and plan.currency != doc.currency:
		message = _("{0}: selling plan {1} is billed in {2}, not {3}.")
		frappe.throw(message.format(label, row.get(LINE_PLAN), plan.currency, doc.currency))
	if line_choices(row) or row.get(COMPOSITE_ID):
		message = _("{0}: a subscription can't carry options or be part of a composite product.")
		frappe.throw(message.format(label))


def price_lines(doc):
	"""Each plan line priced at its plan's rate for one period (its Price List Rate; the rate recalculated). Whether
	a rate changed."""
	changed = False
	quoted = doc.get("party_name") if doc.get("quotation_to") == "Customer" else None
	customer = doc.get("customer") or quoted
	start = doc.get("transaction_date") or doc.get("posting_date")
	for row in doc.get("items") or []:
		if not row.get(LINE_PLAN):
			continue
		check_line(doc, row)
		rate = flt(plan_rate(row.get(LINE_PLAN), customer, start), row.precision("price_list_rate"))
		if flt(row.price_list_rate, row.precision("price_list_rate")) == rate:
			continue
		row.price_list_rate = rate
		row.rate = 0
		changed = True
	return changed


def before_validate(doc, method=None):
	"""Quotation, Sales Order and Sales Invoice ``before_validate``: plan lines priced before ERPNext prices them."""
	price_lines(doc)


def validate(doc, method=None):
	"""Quotation, Sales Order and Sales Invoice ``validate``: a pricing rule that set a plan line's price list rate
	is undone, and the totals recalculated."""
	if price_lines(doc):
		doc.calculate_taxes_and_totals()


@frappe.whitelist(methods=["POST"])
def set_line_plan(line: str, selling_plan: str | None = None):
	"""The cart line ``line`` bought on ``selling_plan`` (one the item offers), or once (empty). Its cart's name."""
	quotation = cart._get_cart_quotation()
	row = next((row for row in quotation.items if row.name == line), None)
	if not row:
		frappe.throw(_("That item is no longer in the cart."))
	if selling_plan and selling_plan not in {plan.name for plan in offered_plans(row.item_code)}:
		frappe.throw(_("{0} can't be bought on that plan.").format(row.item_name))
	row.set(LINE_PLAN, selling_plan or None)
	# every line re-priced from the price list; plan lines by before_validate on save
	cart.apply_cart_settings(quotation=quotation)
	quotation.flags.ignore_permissions = True
	quotation.payment_schedule = []
	with cart.system_permissions():
		quotation.save()
	return {"name": quotation.name}


def start_subscriptions(doc, method=None):
	"""Sales Order ``on_submit``: each plan line starts an ERPNext Subscription one interval after the order date
	(the order paid the first period), renewed and invoiced by ERPNext."""
	for row in doc.items:
		if not row.get(LINE_PLAN) or row.get(LINE_SUBSCRIPTION):
			continue
		plan = subscription_plan(row.get(LINE_PLAN))
		subscription = frappe.get_doc(
			{
				"doctype": "Subscription",
				"party_type": "Customer",
				"party": doc.customer,
				"company": doc.company,
				"start_date": next_start(getdate(doc.transaction_date), plan),
				"generate_invoice_at": "Beginning of the current subscription period",
				"submit_invoice": 1,
				"sales_tax_template": doc.get("taxes_and_charges"),
				"plans": [{"plan": plan.name, "qty": row.qty}],
				SUBSCRIPTION_ORDER: doc.name,
			}
		)
		subscription.flags.ignore_permissions = True
		subscription.insert()
		row.db_set(LINE_SUBSCRIPTION, subscription.name)


def cancel_subscriptions(doc, method=None):
	"""Sales Order ``on_cancel``: the subscriptions it started are cancelled."""
	filters = {SUBSCRIPTION_ORDER: doc.name, "status": ["!=", "Cancelled"]}
	for name in frappe.get_all("Subscription", filters=filters, pluck="name"):
		subscription = frappe.get_doc("Subscription", name)
		subscription.flags.ignore_permissions = True
		subscription.cancel_subscription()


def deliver_renewal(doc, method=None):
	"""Sales Invoice ``on_submit``: a renewal invoice of a webshop subscription gets a draft Delivery Note to the
	order's address by ERPNext's own mapping, each line from the order line's warehouse (None if nothing to ship)."""
	if doc.get("is_return") or not doc.get("subscription"):
		return None
	order_name = frappe.db.get_value("Subscription", doc.subscription, SUBSCRIPTION_ORDER)
	if not order_name:
		return None
	if not any(frappe.get_cached_value("Item", row.item_code, "is_stock_item") for row in doc.items):
		return None
	order = frappe.get_doc("Sales Order", order_name)
	warehouses = {row.item_code: row.warehouse for row in order.items if row.warehouse}
	note = make_delivery_note(doc.name)
	for field in ("shipping_address_name", "shipping_address", "customer_address", "address_display"):
		if order.get(field):
			note.set(field, order.get(field))
	for row in note.items:
		row.warehouse = row.warehouse or warehouses.get(row.item_code)
	note.flags.ignore_permissions = True
	note.insert()
	return note.name
