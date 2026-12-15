# SPDX-License-Identifier: AGPL-3.0-or-later
"""Subscriptions (fork, issue #11) against a real test site: a Website Item's selling plans, a cart line put on
one and priced at its plan's rate, the checks on a plan line, the Sales Order starting a Subscription one interval
later, a renewal invoice getting a draft Delivery Note to the order's address, and cancelling the order."""

from typing import TYPE_CHECKING, cast
from unittest.mock import patch

import frappe
from erpnext.selling.doctype.quotation.test_quotation import make_quotation
from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order
from frappe.tests.utils import FrappeTestCase
from frappe.utils.data import add_months, getdate, nowdate
from webshop.patches.add_subscriptions import execute as run_subscriptions_patch
from webshop.webshop.doctype.webshop_store.test_coupon_code_store import website_item_of
from webshop.webshop.shopping_cart import cart
from webshop.webshop.subscriptions import plans
from webshop.webshop.subscriptions.fields import LINE_PLAN, LINE_SUBSCRIPTION, SUBSCRIPTION_ORDER

if TYPE_CHECKING:
	from erpnext.accounts.doctype.subscription.subscription import Subscription
	from erpnext.selling.doctype.quotation.quotation import Quotation
	from erpnext.selling.doctype.sales_order.sales_order import SalesOrder
	from webshop.webshop.subscriptions.fields import PlanDocument, PlanLine

test_dependencies = ["Item", "Price List", "Customer Group", "Customer"]

ITEM = "_Test Item"
SUBSCRIPTION_PLAN = "_Test Webshop Monthly"
SELLING_PLAN = "_Test Webshop Every Month"
SERVICE = "_Test Webshop Service"


def make_plans() -> None:
	if not frappe.db.exists("Subscription Plan", SUBSCRIPTION_PLAN):
		plan = {
			"doctype": "Subscription Plan",
			"plan_name": SUBSCRIPTION_PLAN,
			"item": ITEM,
			"currency": "INR",
			"price_determination": "Fixed Rate",
			"cost": 80,
			"billing_interval": "Month",
			"billing_interval_count": 1,
		}
		frappe.get_doc(plan).insert()
	if not frappe.db.exists("Webshop Selling Plan", SELLING_PLAN):
		selling_plan = {
			"doctype": "Webshop Selling Plan",
			"plan_name": SELLING_PLAN,
			"label": "Every month",
			"subscription_plan": SUBSCRIPTION_PLAN,
		}
		frappe.get_doc(selling_plan).insert()
	web_item = frappe.get_doc("Website Item", website_item_of(ITEM))
	web_item.set("selling_plans", [{"selling_plan": SELLING_PLAN}])
	web_item.save()


def make_service() -> str:
	"""A non-stock Item: nothing to ship."""
	if not frappe.db.exists("Item", SERVICE):
		item = {
			"doctype": "Item",
			"item_code": SERVICE,
			"item_name": SERVICE,
			"item_group": "_Test Item Group",
			"stock_uom": "_Test UOM",
			"is_stock_item": 0,
		}
		frappe.get_doc(item).insert()
	return SERVICE


def plan_order() -> "SalesOrder":
	"""A submitted Sales Order of one _Test Item line on the plan."""
	order: SalesOrder = make_sales_order(item_code=ITEM, qty=2, rate=100, do_not_save=True)
	order.items[0].set(LINE_PLAN, SELLING_PLAN)
	order.insert()
	order.submit()
	return order


def cart_quotation() -> "Quotation":
	quotation: Quotation = make_quotation(item_code=ITEM, qty=1, do_not_submit=True)
	return quotation


def plan_document(currency: str, **line: object) -> tuple[PlanDocument, PlanLine]:
	"""An unsaved Quotation in ``currency`` with one _Test Item line on the plan, ``line`` changed; and the line."""
	row = {"idx": 1, "item_code": ITEM, LINE_PLAN: SELLING_PLAN, **line}
	doc = cast("PlanDocument", frappe.get_doc({"doctype": "Quotation", "currency": currency, "items": [row]}))
	return doc, cast("PlanLine", doc.items[0])


def subscription_of(order: "SalesOrder") -> Subscription:
	name = frappe.db.get_value("Sales Order Item", order.items[0].name, LINE_SUBSCRIPTION)
	return cast("Subscription", frappe.get_doc("Subscription", str(name)))


class TestSubscriptions(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		run_subscriptions_patch()
		make_plans()

	def tearDown(self):
		frappe.db.rollback()

	def test_the_patch_adds_the_fields(self):
		self.assertTrue(frappe.get_meta("Website Item").has_field("selling_plans"))
		self.assertTrue(frappe.get_meta("Sales Order Item").has_field(LINE_SUBSCRIPTION))
		self.assertTrue(frappe.get_meta("Subscription").has_field(SUBSCRIPTION_ORDER))

	def test_the_offered_plans(self):
		shown = plans.webshop_selling_plans(ITEM)
		self.assertEqual([(plan.name, plan.label) for plan in shown], [(SELLING_PLAN, "Every month")])
		self.assertIn("80", shown[0].price)
		frappe.db.set_value("Webshop Selling Plan", SELLING_PLAN, "enabled", 0)
		frappe.clear_document_cache("Webshop Selling Plan", SELLING_PLAN)
		self.assertEqual(plans.offered_plans(ITEM), [])
		self.assertEqual(plans.offered_plans("_Test Item 2"), [])

	def test_the_intervals(self):
		start = getdate("2026-01-31")
		for interval, count, expected in (
			("Day", 3, "2026-02-03"),
			("Week", 2, "2026-02-14"),
			("Month", 1, "2026-02-28"),
			("Year", 1, "2027-01-31"),
		):
			plan = plans.Plan(name=SUBSCRIPTION_PLAN, billing_interval=interval, billing_interval_count=count)
			self.assertEqual(getdate(plans.next_start(start, plan)), getdate(expected), interval)

	def test_a_plan_line_is_priced_at_the_plan(self):
		quotation = cart_quotation()
		quotation.items[0].set(LINE_PLAN, SELLING_PLAN)
		quotation.save()
		self.assertEqual((quotation.items[0].price_list_rate, quotation.items[0].rate), (80, 80))
		self.assertFalse(plans.price_lines(cast("PlanDocument", quotation)), "priced once")

	def test_a_plan_line_must_fit(self):
		for change in (
			{"item_code": "_Test Item 2"},
			{"webshop_options": '[{"option": "x"}]'},
			{"webshop_composite_id": "abc"},
		):
			with self.assertRaises(frappe.ValidationError, msg=str(change)):
				plans.check_line(*plan_document("INR", **change))
		with self.assertRaises(frappe.ValidationError):
			plans.check_line(*plan_document("USD"))
		with (
			patch.object(plans, "subscription_plan", return_value=None),
			self.assertRaises(frappe.ValidationError),
		):
			plans.check_line(*plan_document("INR"))
		plans.check_line(*plan_document("INR"))

	def test_validate_puts_the_plan_rate_back(self):
		quotation = cart_quotation()
		quotation.items[0].set(LINE_PLAN, SELLING_PLAN)
		plans.validate(quotation)
		self.assertEqual((quotation.items[0].price_list_rate, quotation.items[0].rate), (80, 80))

	def test_the_cart_line_plan(self):
		quotation = cart_quotation()
		with (
			patch.object(cart, "_get_cart_quotation", return_value=quotation),
			patch.object(cart, "apply_cart_settings"),
		):
			plans.set_line_plan(quotation.items[0].name, SELLING_PLAN)
			self.assertEqual(quotation.items[0].get(LINE_PLAN), SELLING_PLAN)
			plans.set_line_plan(quotation.items[0].name, "")
			self.assertIsNone(quotation.items[0].get(LINE_PLAN))
			with self.assertRaises(frappe.ValidationError):
				plans.set_line_plan(quotation.items[0].name, "_Test No Such Plan")
			with self.assertRaises(frappe.ValidationError):
				plans.set_line_plan("no-such-line", SELLING_PLAN)

	def test_the_order_starts_a_subscription_one_interval_later(self):
		order = plan_order()
		subscription = subscription_of(order)
		name = str(subscription.name)
		self.assertEqual(getdate(subscription.start_date), getdate(add_months(order.transaction_date, 1)))
		parties = (subscription.party, subscription.get(SUBSCRIPTION_ORDER))
		self.assertEqual(parties, (order.customer, order.name))
		self.assertEqual([(row.plan, row.qty) for row in subscription.plans], [(SUBSCRIPTION_PLAN, 2)])
		self.assertFalse(frappe.db.exists("Sales Invoice", {"subscription": name}), "the order paid period 1")
		order.reload()
		order.cancel()
		self.assertEqual(frappe.db.get_value("Subscription", name, "status"), "Cancelled")

	def test_a_renewal_invoice_gets_a_delivery_note(self):
		order = plan_order()
		subscription = subscription_of(order)
		name = str(subscription.name)
		subscription.process(posting_date=subscription.start_date)
		invoice = frappe.db.get_value("Sales Invoice", {"subscription": name, "docstatus": 1})
		self.assertTrue(invoice)
		filters = {"against_sales_invoice": invoice}
		fields = ["parent", "warehouse", "qty"]
		note = frappe.db.get_value("Delivery Note Item", filters, fields, as_dict=True)
		assert note is not None
		self.assertEqual((note["warehouse"], note["qty"]), (order.items[0].warehouse, 2))
		self.assertEqual(frappe.db.get_value("Delivery Note", str(note["parent"]), "docstatus"), 0)
		self.assertIsNone(plans.deliver_renewal(frappe.get_doc({"doctype": "Sales Invoice", "items": []})))
		renewal = {"doctype": "Sales Invoice", "subscription": name, "items": [{"item_code": ITEM}]}
		frappe.db.set_value("Subscription", name, SUBSCRIPTION_ORDER, None)
		self.assertIsNone(plans.deliver_renewal(frappe.get_doc(renewal)), "a subscription of no order")
		frappe.db.set_value("Subscription", name, SUBSCRIPTION_ORDER, order.name)
		renewal["items"] = [{"item_code": make_service()}]
		self.assertIsNone(plans.deliver_renewal(frappe.get_doc(renewal)), "nothing to ship")
		monthly = plans.next_start(getdate(nowdate()), plans.Plan(name=SUBSCRIPTION_PLAN))
		self.assertEqual(getdate(monthly), getdate(add_months(nowdate(), 1)), "Month by default")
