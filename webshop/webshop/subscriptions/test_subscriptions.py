# SPDX-License-Identifier: AGPL-3.0-or-later
"""Subscriptions (fork, issue #11) against a real test site: a Website Item's selling plans, a cart line put on
one and priced at its plan's rate, the checks on a plan line, the Sales Order starting a Subscription one interval
later, a renewal invoice getting a draft Delivery Note to the order's address, and cancelling the order."""

from unittest.mock import patch

import frappe
from erpnext.selling.doctype.quotation.test_quotation import make_quotation
from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_months, getdate, nowdate
from webshop.patches.add_subscriptions import execute as run_subscriptions_patch
from webshop.webshop.doctype.website_item.website_item import make_website_item
from webshop.webshop.shopping_cart import cart
from webshop.webshop.subscriptions import plans
from webshop.webshop.subscriptions.fields import LINE_PLAN, LINE_SUBSCRIPTION, SUBSCRIPTION_ORDER

test_dependencies = ["Item", "Price List", "Customer Group", "Customer"]

ITEM = "_Test Item"
SUBSCRIPTION_PLAN = "_Test Webshop Monthly"
SELLING_PLAN = "_Test Webshop Every Month"


def make_plans():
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
	name = (
		frappe.db.get_value("Website Item", {"item_code": ITEM})
		or make_website_item(frappe.get_doc("Item", ITEM))[0]
	)
	web_item = frappe.get_doc("Website Item", name)
	web_item.set("selling_plans", [{"selling_plan": SELLING_PLAN}])
	web_item.save()


def plan_order():
	"""A submitted Sales Order of one _Test Item line on the plan."""
	order = make_sales_order(item_code=ITEM, qty=2, rate=100, do_not_save=True)
	order.items[0].set(LINE_PLAN, SELLING_PLAN)
	order.insert()
	order.submit()
	return order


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
			plan = frappe._dict(billing_interval=interval, billing_interval_count=count)
			self.assertEqual(getdate(plans.next_start(start, plan)), getdate(expected), interval)

	def test_a_plan_line_is_priced_at_the_plan(self):
		quotation = make_quotation(item_code=ITEM, qty=1, do_not_submit=True)
		quotation.items[0].set(LINE_PLAN, SELLING_PLAN)
		quotation.save()
		self.assertEqual((quotation.items[0].price_list_rate, quotation.items[0].rate), (80, 80))
		self.assertFalse(plans.price_lines(quotation), "priced once")

	def test_a_plan_line_must_fit(self):
		for change in (
			{"item_code": "_Test Item 2"},
			{"webshop_options": '[{"option": "x"}]'},
			{"webshop_composite_id": "abc"},
		):
			row = frappe._dict(idx=1, item_code=ITEM, **{LINE_PLAN: SELLING_PLAN, **change})
			with self.assertRaises(frappe.ValidationError, msg=str(change)):
				plans.check_line(frappe._dict(currency="INR"), row)
		row = frappe._dict(idx=1, item_code=ITEM, **{LINE_PLAN: SELLING_PLAN})
		with self.assertRaises(frappe.ValidationError):
			plans.check_line(frappe._dict(currency="USD"), row)
		plans.check_line(frappe._dict(currency="INR"), row)

	def test_the_cart_line_plan(self):
		quotation = make_quotation(item_code=ITEM, qty=1, do_not_submit=True)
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
		name = frappe.db.get_value("Sales Order Item", order.items[0].name, LINE_SUBSCRIPTION)
		subscription = frappe.get_doc("Subscription", name)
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
		name = frappe.db.get_value("Sales Order Item", order.items[0].name, LINE_SUBSCRIPTION)
		subscription = frappe.get_doc("Subscription", name)
		subscription.process(posting_date=subscription.start_date)
		invoice = frappe.db.get_value("Sales Invoice", {"subscription": name, "docstatus": 1})
		self.assertTrue(invoice)
		filters = {"against_sales_invoice": invoice}
		fields = ["parent", "warehouse", "qty"]
		note = frappe.db.get_value("Delivery Note Item", filters, fields, as_dict=True)
		self.assertEqual((note.warehouse, note.qty), (order.items[0].warehouse, 2))
		self.assertEqual(frappe.db.get_value("Delivery Note", note.parent, "docstatus"), 0)
		self.assertIsNone(plans.deliver_renewal(frappe._dict(is_return=0, subscription=None, items=[])))
		monthly = plans.next_start(nowdate(), frappe._dict())
		self.assertEqual(getdate(monthly), getdate(add_months(nowdate(), 1)), "Month by default")
