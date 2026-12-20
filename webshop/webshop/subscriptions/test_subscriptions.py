# SPDX-License-Identifier: AGPL-3.0-or-later
"""Subscriptions (fork, issue #11) against a real test site: a Website Item's selling plans, a cart line put on
one and priced at its plan's rate (plus its options' surcharge), a composite put on its own plan, the checks on a
plan line, the Sales Order starting a Subscription one interval later (with plan rows for a surcharge and for a
composite's parts), a renewal invoice's Delivery Note to the order's address (submitted when the stock is there,
else a draft and a ToDo for the Stock User role), and cancelling the order."""

import json
from typing import TYPE_CHECKING, cast
from unittest.mock import MagicMock, patch

import frappe
from erpnext.selling.doctype.quotation.test_quotation import make_quotation
from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order
from erpnext.stock.doctype.stock_entry.stock_entry_utils import make_stock_entry
from frappe.tests.utils import FrappeTestCase
from frappe.utils.data import add_months, getdate, nowdate
from webshop.patches.add_subscriptions import execute as run_subscriptions_patch
from webshop.tests.typed_helpers import process_subscription
from webshop.webshop.composites.fields import COMPOSITE_ID, COMPOSITE_ITEM, UNIT_QTY
from webshop.webshop.composites.test_composites import BASE, EXTRA, PC, make_composite
from webshop.webshop.doctype.webshop_store.test_coupon_code_store import website_item_of
from webshop.webshop.line_pickers.test_line_pickers import MultipleItems
from webshop.webshop.product_options.fields import BASE_RATE, OPTIONS, OPTIONS_RATE
from webshop.webshop.shopping_cart import cart
from webshop.webshop.subscriptions import plans
from webshop.webshop.subscriptions.fields import LINE_PLAN, LINE_SUBSCRIPTION, SUBSCRIPTION_ORDER

if TYPE_CHECKING:
	from erpnext.accounts.doctype.subscription.subscription import Subscription
	from erpnext.selling.doctype.quotation.quotation import Quotation
	from erpnext.selling.doctype.sales_order.sales_order import SalesOrder
	from erpnext.stock.doctype.delivery_note.delivery_note import DeliveryNote
	from webshop.webshop.subscriptions.fields import PlanDocument, PlanLine

test_dependencies: list[str] = ["Item", "Price List", "Customer Group", "Customer"]

ITEM = "_Test Item"
SUBSCRIPTION_PLAN = "_Test Webshop Monthly"
SELLING_PLAN = "_Test Webshop Every Month"
SERVICE = "_Test Webshop Service"
COMPOSITE_SUBSCRIPTION_PLAN = "_Test Webshop PC Monthly"
COMPOSITE_PLAN = "_Test Webshop PC Every Month"
SURCHARGE = json.dumps(
	[
		{
			"option": "_Test Option",
			"label": "Colour",
			"type": "Select",
			"value": "Red",
			"price_type": "Flat",
			"price_modifier": 10,
		}
	]
)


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


def make_composite_plan() -> str:
	"""The composite PC on a monthly plan of its own; its Website Item's name."""
	web_item = make_composite()
	if not frappe.db.exists("Subscription Plan", COMPOSITE_SUBSCRIPTION_PLAN):
		plan = {
			"doctype": "Subscription Plan",
			"plan_name": COMPOSITE_SUBSCRIPTION_PLAN,
			"item": PC,
			"currency": "INR",
			"price_determination": "Fixed Rate",
			"cost": 0,
			"billing_interval": "Month",
			"billing_interval_count": 1,
		}
		frappe.get_doc(plan).insert()
	if not frappe.db.exists("Webshop Selling Plan", COMPOSITE_PLAN):
		selling_plan = {
			"doctype": "Webshop Selling Plan",
			"plan_name": COMPOSITE_PLAN,
			"label": "Every month",
			"subscription_plan": COMPOSITE_SUBSCRIPTION_PLAN,
		}
		frappe.get_doc(selling_plan).insert()
	web_item.set("selling_plans", [{"selling_plan": COMPOSITE_PLAN}])
	web_item.save()
	return str(web_item.name)


def composite_lines(web_item: str, plan: str | None = COMPOSITE_PLAN) -> list[dict[str, object]]:
	"""A composite's two part lines (2 x _Test Item at 100, 4 x _Test Item 2 at 50) on ``plan``."""
	group = {COMPOSITE_ID: "_test_pc", COMPOSITE_ITEM: web_item, LINE_PLAN: plan}
	return [
		{"item_code": BASE, "qty": 2, "rate": 100, UNIT_QTY: 1, **group},
		{"item_code": EXTRA, "qty": 4, "rate": 50, UNIT_QTY: 2, **group},
	]


def quotation_of(lines: list[dict[str, object]]) -> PlanDocument:
	"""An unsaved INR Quotation of ``lines``."""
	return cast("PlanDocument", frappe.get_doc({"doctype": "Quotation", "currency": "INR", "items": lines}))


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


def plan_order(qty: float = 2, options: str | None = None) -> "SalesOrder":
	"""A submitted Sales Order of one _Test Item line on the plan, ``qty`` of them with ``options``."""
	order: SalesOrder = make_sales_order(item_code=ITEM, qty=qty, rate=100, do_not_save=True)
	plan_lines(order)[0].set(LINE_PLAN, SELLING_PLAN)
	plan_lines(order)[0].set(OPTIONS, options)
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
	return doc, doc.items[0]


def plan_lines(doc: object) -> list[PlanLine]:
	"""A selling document's lines, typed."""
	return cast("PlanDocument", doc).items


def subscription_of(order: "SalesOrder") -> Subscription:
	name = frappe.db.get_value("Sales Order Item", plan_lines(order)[0].name, LINE_SUBSCRIPTION)
	return frappe.get_doc("Subscription", str(name))


class TestSubscriptions(FrappeTestCase):
	def setUp(self) -> None:
		frappe.set_user("Administrator")
		run_subscriptions_patch()
		make_plans()

	def tearDown(self) -> None:
		frappe.db.rollback()

	def test_the_patch_adds_the_fields(self) -> None:
		self.assertTrue(frappe.get_meta("Website Item").has_field("selling_plans"))
		self.assertTrue(frappe.get_meta("Sales Order Item").has_field(LINE_SUBSCRIPTION))
		self.assertTrue(frappe.get_meta("Subscription").has_field(SUBSCRIPTION_ORDER))

	def test_the_offered_plans(self) -> None:
		shown = plans.webshop_selling_plans(ITEM)
		self.assertEqual([(plan.name, plan.label) for plan in shown], [(SELLING_PLAN, "Every month")])
		self.assertIn("80", shown[0].price)
		frappe.db.set_value("Webshop Selling Plan", SELLING_PLAN, "enabled", 0)
		frappe.clear_document_cache("Webshop Selling Plan", SELLING_PLAN)
		self.assertEqual(plans.offered_plans(ITEM), [])
		self.assertEqual(plans.offered_plans("_Test Item 2"), [])

	def test_the_intervals(self) -> None:
		start = getdate("2026-01-31")
		for interval, count, expected in (
			("Day", 3, "2026-02-03"),
			("Week", 2, "2026-02-14"),
			("Month", 1, "2026-02-28"),
			("Year", 1, "2027-01-31"),
		):
			plan = plans.Plan(name=SUBSCRIPTION_PLAN, billing_interval=interval, billing_interval_count=count)
			self.assertEqual(getdate(plans.next_start(start, plan)), getdate(expected), interval)

	def test_a_plan_line_is_priced_at_the_plan(self) -> None:
		quotation = cart_quotation()
		plan_lines(quotation)[0].set(LINE_PLAN, SELLING_PLAN)
		quotation.save()
		self.assertEqual((plan_lines(quotation)[0].price_list_rate, plan_lines(quotation)[0].rate), (80, 80))
		self.assertFalse(plans.price_lines(cast("PlanDocument", quotation)), "priced once")

	def test_a_plan_line_must_fit(self) -> None:
		# A composite's part may be on its composite's plan since #11 (test_a_composite_shares_one_plan).
		with self.assertRaises(frappe.ValidationError, msg="another item's plan"):
			plans.check_line(*plan_document("INR", item_code="_Test Item 2"))
		with self.assertRaises(frappe.ValidationError):
			plans.check_line(*plan_document("USD"))
		with (
			patch.object(plans, "subscription_plan", return_value=None),
			self.assertRaises(frappe.ValidationError),
		):
			plans.check_line(*plan_document("INR"))
		plans.check_line(*plan_document("INR"))

	def test_validate_puts_the_plan_rate_back(self) -> None:
		quotation = cart_quotation()
		plan_lines(quotation)[0].set(LINE_PLAN, SELLING_PLAN)
		plans.validate(quotation)
		self.assertEqual((plan_lines(quotation)[0].price_list_rate, plan_lines(quotation)[0].rate), (80, 80))

	def test_the_cart_line_plan(self) -> None:
		quotation = cart_quotation()
		with (
			patch.object(cart, "_get_cart_quotation", return_value=quotation),
			patch.object(cart, "apply_cart_settings"),
		):
			plans.set_line_plan(str(plan_lines(quotation)[0].name), SELLING_PLAN)
			self.assertEqual(plan_lines(quotation)[0].get(LINE_PLAN), SELLING_PLAN)
			plans.set_line_plan(str(plan_lines(quotation)[0].name), "")
			self.assertIsNone(plan_lines(quotation)[0].get(LINE_PLAN))
			with self.assertRaises(frappe.ValidationError):
				plans.set_line_plan(str(plan_lines(quotation)[0].name), "_Test No Such Plan")
			with self.assertRaises(frappe.ValidationError):
				plans.set_line_plan("no-such-line", SELLING_PLAN)

	def test_the_order_starts_a_subscription_one_interval_later(self) -> None:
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

	def test_a_renewal_short_of_stock_stays_a_draft(self) -> None:
		order = plan_order(qty=100000)
		subscription = subscription_of(order)
		name = str(subscription.name)
		process_subscription(subscription, subscription.start_date)
		invoice = frappe.db.get_value("Sales Invoice", {"subscription": name, "docstatus": 1})
		self.assertTrue(invoice)
		filters = {"against_sales_invoice": invoice}
		fields = ["parent", "warehouse", "qty"]
		note = frappe.db.get_value("Delivery Note Item", filters, fields, as_dict=True)
		assert note is not None
		self.assertEqual((note["warehouse"], note["qty"]), (plan_lines(order)[0].warehouse, 100000))
		self.assertEqual(frappe.db.get_value("Delivery Note", str(note["parent"]), "docstatus"), 0)
		todo = frappe.db.get_value(
			"ToDo", {"reference_name": note["parent"], "role": plans.STOCK_ROLE}, "description"
		)
		self.assertIn(ITEM, str(todo), "the Stock User role is told which line is short")
		self.assertIsNone(plans.deliver_renewal(frappe.get_doc({"doctype": "Sales Invoice", "items": []})))
		renewal = {"doctype": "Sales Invoice", "subscription": name, "items": [{"item_code": ITEM}]}
		frappe.db.set_value("Subscription", name, SUBSCRIPTION_ORDER, None)
		self.assertIsNone(plans.deliver_renewal(frappe.get_doc(renewal)), "a subscription of no order")
		frappe.db.set_value("Subscription", name, SUBSCRIPTION_ORDER, order.name)
		renewal["items"] = [{"item_code": make_service()}]
		self.assertIsNone(plans.deliver_renewal(frappe.get_doc(renewal)), "nothing to ship")
		monthly = plans.next_start(getdate(nowdate()), plans.Plan(name=SUBSCRIPTION_PLAN))
		self.assertEqual(getdate(monthly), getdate(add_months(nowdate(), 1)), "Month by default")

	def test_a_renewal_with_its_stock_is_submitted(self) -> None:
		order = plan_order()
		make_stock_entry(item_code=ITEM, target=str(plan_lines(order)[0].warehouse), qty=10, basic_rate=50)
		subscription = subscription_of(order)
		process_subscription(subscription, subscription.start_date)
		invoice = frappe.db.get_value("Sales Invoice", {"subscription": subscription.name, "docstatus": 1})
		note = frappe.db.get_value("Delivery Note Item", {"against_sales_invoice": invoice}, "parent")
		self.assertEqual(frappe.db.get_value("Delivery Note", str(note), "docstatus"), 1)
		self.assertFalse(frappe.db.exists("ToDo", {"reference_name": note}))

	def test_a_refused_submit_leaves_a_draft_and_a_todo(self) -> None:
		order = plan_order()
		subscription = subscription_of(order)
		with (
			patch.object(plans, "short_lines", return_value=[]),
			patch.object(plans, "submit_note", return_value="_Test refusal"),
		):
			process_subscription(subscription, subscription.start_date)
		invoice = frappe.db.get_value("Sales Invoice", {"subscription": subscription.name, "docstatus": 1})
		note = frappe.db.get_value("Delivery Note Item", {"against_sales_invoice": invoice}, "parent")
		self.assertEqual(frappe.db.get_value("Delivery Note", str(note), "docstatus"), 0)
		todo = frappe.db.get_value("ToDo", {"reference_name": note}, "description")
		self.assertIn("_Test refusal", str(todo))

	def test_submit_note_undoes_only_a_refused_submit(self) -> None:
		mock = MagicMock()
		note = cast("DeliveryNote", mock)
		mock.submit.side_effect = frappe.ValidationError("_Test no serial")
		self.assertEqual(plans.submit_note(note), "_Test no serial")
		mock.submit.side_effect = None
		self.assertIsNone(plans.submit_note(note))

	def test_short_lines_counts_only_stock_lines(self) -> None:
		service = MagicMock(item_code=make_service(), warehouse=None, stock_qty=1, qty=1)
		note = cast("DeliveryNote", MagicMock(items=[service]))
		self.assertEqual(plans.short_lines(note), [], "a service line is never short")

	def test_a_plan_line_with_options_adds_their_surcharge(self) -> None:
		quotation = cart_quotation()
		plan_lines(quotation)[0].set(LINE_PLAN, SELLING_PLAN)
		plan_lines(quotation)[0].set(OPTIONS, SURCHARGE)
		quotation.save()
		row = plan_lines(quotation)[0]
		priced = (row.price_list_rate, row.rate, row.get(BASE_RATE), row.get(OPTIONS_RATE))
		self.assertEqual(priced, (90, 90, 80, 10))
		self.assertFalse(plans.price_lines(cast("PlanDocument", quotation)), "priced once")
		quotation.save()
		self.assertEqual(plan_lines(quotation)[0].rate, 90, "the options' own pricing agrees")

	def test_the_surcharge_renews_as_a_plan_row_of_its_own(self) -> None:
		order = plan_order(options=SURCHARGE)
		rows = [(row.plan, row.qty) for row in subscription_of(order).plans]
		self.assertEqual(rows[0], (SUBSCRIPTION_PLAN, 2))
		surcharge = frappe.db.get_value("Subscription Plan", rows[1][0], ["item", "cost"], as_dict=True)
		assert surcharge is not None
		self.assertEqual((surcharge["item"], surcharge["cost"], rows[1][1]), (plans.SURCHARGE_ITEM, 10, 2))
		again = plan_order(options=SURCHARGE)
		self.assertEqual(subscription_of(again).plans[1].plan, rows[1][0], "the surcharge's plan is reused")

	def test_a_composite_on_a_plan(self) -> None:
		web_item = make_composite_plan()
		order: SalesOrder = make_sales_order(item_code=ITEM, qty=1, rate=100, do_not_save=True)
		first = plan_lines(order)[0]
		where = {"delivery_date": first.get("delivery_date"), "warehouse": first.warehouse}
		order.set("items", [])
		for line in composite_lines(web_item):
			order.append("items", {**line, **where})
		order.insert()
		self.assertEqual([row.rate for row in plan_lines(order)], [100, 50], "each part keeps its own price")
		order.submit()
		subscribed = [row.name for row in plan_lines(order)]
		names = {frappe.db.get_value("Sales Order Item", name, LINE_SUBSCRIPTION) for name in subscribed}
		self.assertEqual(len(names), 1, "one Subscription for the composite")
		subscription = frappe.get_doc("Subscription", str(names.pop()))
		rows = subscription.plans
		parts = [(frappe.db.get_value("Subscription Plan", r.plan, "item"), r.qty) for r in rows]
		self.assertEqual(parts, [(BASE, 2), (EXTRA, 4)])

	def test_a_composite_shares_one_plan(self) -> None:
		web_item = make_composite_plan()
		self.assertEqual(plans.webshop_plan_item(cast("PlanLine", frappe._dict(item_code=BASE))), BASE)
		lines = composite_lines(web_item)
		lines[1][LINE_PLAN] = None
		doc = quotation_of(lines)
		with self.assertRaises(frappe.ValidationError):
			plans.check_line(doc, doc.items[0])
		lines[0][LINE_PLAN] = SELLING_PLAN
		lines[1][LINE_PLAN] = SELLING_PLAN
		doc = quotation_of(lines)
		with self.assertRaises(frappe.ValidationError, msg="a part on its item's own plan"):
			plans.check_line(doc, doc.items[0])

	def test_the_cart_puts_a_whole_composite_on_a_plan(self) -> None:
		web_item = make_composite_plan()
		quotation = cart_quotation()
		for line in composite_lines(web_item, plan=None):
			quotation.append("items", line)
		with (
			patch.object(cart, "_get_cart_quotation", return_value=quotation),
			patch.object(cart, "apply_cart_settings"),
			MultipleItems(1),
		):
			quotation.save()  # the parts' lines get their names, which the cart row sends
			plans.set_line_plan(str(plan_lines(quotation)[1].name), COMPOSITE_PLAN)
			got = [row.get(LINE_PLAN) for row in plan_lines(quotation)]
			self.assertEqual(got, [None, COMPOSITE_PLAN, COMPOSITE_PLAN], "every part, and only them")
