# SPDX-License-Identifier: AGPL-3.0-or-later
"""Discount conditions (fork, issue #1) against a real test site: a shared use limit, a schedule, shipping methods
and destinations, combination with other discounts (exclusive, or discarding lower-priority rules), and excluded
items, on Sales Orders; a coupon rule that fails one refuses its code."""

import datetime
from typing import TYPE_CHECKING, cast
from unittest.mock import patch

import frappe
from erpnext.selling.doctype.sales_order.sales_order import make_sales_invoice
from frappe.tests.utils import FrappeTestCase
from frappe.utils.data import getdate
from webshop.patches.add_discount_conditions import execute as run_discount_conditions_patch
from webshop.webshop.discounts import rule_conditions
from webshop.webshop.discounts.coupon_limits import CouponLimitReachedError, CouponNotEligibleError
from webshop.webshop.discounts.fields import WEEKDAYS
from webshop.webshop.discounts.rule_conditions import in_window, not_combined, unmet
from webshop.webshop.discounts.test_coupon_limits import make_code
from webshop.webshop.discounts.test_rule_limits import (
	ITEM,
	OTHER_ITEM,
	TWO_LINES,
	as_document,
	make_rule,
	order,
	unsaved_order,
	unsaved_rule,
)

if TYPE_CHECKING:
	from webshop.webshop.discounts.fields import LimitedPricingRule, SellingDocument, SellingLine
	from webshop.webshop.discounts.rule_conditions import Applied
	from webshop.webshop.doctype.webshop_discount_schedule.webshop_discount_schedule import (
		WebshopDiscountSchedule,
	)

test_dependencies: list[str] = ["Customer", "Item", "Price List", "Customer Group", "Currency Exchange"]

TODAY = WEEKDAYS[getdate().weekday()]
OTHER_DAY = WEEKDAYS[(getdate().weekday() + 1) % 7]


def transaction_rule(**fields: object) -> LimitedPricingRule:
	"""An automatic 10% off the whole document."""
	return make_rule(apply_on="Transaction", items=[], title="_Test Rule Conditions Transaction", **fields)


def window(weekday: str = "", start: str | None = None, end: str | None = None) -> "WebshopDiscountSchedule":
	schedule = frappe.get_doc(
		{"doctype": "Webshop Discount Schedule", "weekday": weekday, "from_time": start, "to_time": end}
	)
	return cast("WebshopDiscountSchedule", schedule)


def applied(**fields: object) -> "Applied":
	"""A rule with ``fields`` as ERPNext applied it, on no lines."""
	return unsaved_rule(**fields), []


class TestRuleConditions(FrappeTestCase):
	def setUp(self) -> None:
		frappe.set_user("Administrator")

	def tearDown(self) -> None:
		frappe.db.rollback()

	def test_the_patch_adds_the_fields(self) -> None:
		run_discount_conditions_patch()
		meta = frappe.get_meta("Pricing Rule")
		for field in ("shared_use_limit", "exclusive_discount", "excluded_items", "discount_schedule"):
			self.assertTrue(meta.has_field(field), field)

	def test_shared_use_limit_of_an_automatic_rule(self) -> None:
		make_rule(shared_use_limit=1)
		first = order(submit=True)
		self.assertEqual(first.net_total, 900)
		self.assertEqual(order(customer="_Test Customer 1").net_total, 1000, "every customer's uses count")
		invoice = make_sales_invoice(str(first.name)).insert()
		self.assertEqual(invoice.net_total, 900, "the invoice of the order is that order's use")

	def test_shared_use_limit_of_a_coupon_rule(self) -> None:
		rule = make_rule(coupon_code_based=1, shared_use_limit=1)
		make_code("_TSHAREDA", rule)
		make_code("_TSHAREDB", rule)
		first = order(coupon_code="_TSHAREDA", submit=True)
		self.assertEqual(first.net_total, 900)
		with self.assertRaises(CouponLimitReachedError):
			order(customer="_Test Customer 1", coupon_code="_TSHAREDB")
		invoice = make_sales_invoice(str(first.name)).insert()
		self.assertEqual(invoice.net_total, 900, "the invoice of the order is that order's use")

	def test_schedule(self) -> None:
		rule = make_rule(discount_schedule=[{"weekday": TODAY}])
		self.assertEqual(order().net_total, 900)
		rule.discount_schedule[0].weekday = OTHER_DAY
		rule.save()
		self.assertEqual(order().net_total, 1000)

	def test_a_coupon_out_of_schedule_is_refused(self) -> None:
		rule = make_rule(coupon_code_based=1, discount_schedule=[{"weekday": OTHER_DAY}])
		make_code("_TSCHEDULED", rule)
		with self.assertRaises(CouponNotEligibleError):
			order(coupon_code="_TSCHEDULED")

	def test_windows(self) -> None:
		monday = datetime.date(2026, 12, 14)
		self.assertEqual(monday.weekday(), 0)
		noon, late = datetime.time(12), datetime.time(23, 30)
		self.assertTrue(in_window(window(), monday, noon))
		self.assertTrue(in_window(window("Monday"), monday, None))
		self.assertFalse(in_window(window("Tuesday"), monday, None))
		self.assertTrue(in_window(window(start="09:00:00", end="17:00:00"), monday, noon))
		self.assertFalse(in_window(window(start="09:00:00", end="11:00:00"), monday, noon))
		self.assertTrue(in_window(window(start="09:00:00"), monday, late), "no end: until midnight")
		self.assertTrue(in_window(window(start="22:00:00", end="02:00:00"), monday, late), "past midnight")
		self.assertFalse(in_window(window(start="22:00:00", end="02:00:00"), monday, noon))
		self.assertTrue(in_window(window(end="13:00:00"), monday, noon), "no start: from midnight")

	def test_an_old_document_is_judged_by_its_date_alone(self) -> None:
		rule = unsaved_rule(
			discount_schedule=[{"weekday": TODAY, "from_time": "00:00:00", "to_time": "00:00:01"}]
		)
		# The site's today (TODAY is its weekday), not the runner's: the site's timezone may be a day ahead.
		today = getdate()
		last_week = unsaved_order(transaction_date=today - datetime.timedelta(days=7))
		self.assertTrue(rule_conditions.in_schedule(rule, last_week))

	def test_shipping_methods_and_destinations(self) -> None:
		rule = unsaved_rule(required_shipping_rules=[{"shipping_rule": "_T-Courier"}])
		self.assertIsNotNone(unmet(rule, unsaved_order(shipping_rule="_T-Post")))
		self.assertIsNone(unmet(rule, unsaved_order(shipping_rule="_T-Courier")))
		zoned = unsaved_rule(required_shipping_zones=[{"country": "Canada", "state": None}])
		with patch.object(rule_conditions, "ships_to", return_value=False):
			self.assertIsNotNone(unmet(zoned, unsaved_order()))
		with patch.object(rule_conditions, "ships_to", return_value=True):
			self.assertIsNone(unmet(zoned, unsaved_order()))

	def test_an_exclusive_rule_takes_the_others_off(self) -> None:
		make_rule()
		transaction_rule(exclusive_discount=1, priority="2")
		so = order()
		self.assertEqual([row.discount_amount for row in so.items], [0])
		self.assertEqual((so.additional_discount_percentage, so.grand_total), (10, 900))

	def test_an_exclusive_item_rule_takes_the_transaction_rule_off(self) -> None:
		make_rule(exclusive_discount=1)
		transaction_rule()
		so = order()
		self.assertEqual((so.net_total, so.discount_amount, so.grand_total), (900, 0, 900))

	def test_a_rule_that_stops_further_rules(self) -> None:
		make_rule(stop_further_rules=1, priority="2")
		transaction_rule(priority="1")
		self.assertEqual(order().grand_total, 900, "the lower-priority transaction rule is discarded")

	def test_combination_picks(self) -> None:
		high = applied(exclusive_discount=1, priority="3")
		low = applied(exclusive_discount=1, priority="1")
		plain = applied(priority="5")
		self.assertEqual(not_combined([low, high, plain]), [low, plain])
		stop = applied(stop_further_rules=1, priority="3")
		lower = applied(priority="1")
		self.assertEqual(not_combined([stop, lower, plain]), [lower])
		self.assertEqual(not_combined([plain]), [])

	def test_a_coupon_that_cant_be_combined_is_refused(self) -> None:
		make_rule(exclusive_discount=1, priority="5")
		rule = transaction_rule(coupon_code_based=1)
		make_code("_TCOMBINED", rule)
		with self.assertRaises(CouponNotEligibleError):
			order(coupon_code="_TCOMBINED")

	def test_excluded_items_of_an_item_rule(self) -> None:
		make_rule(excluded_items=[{"item_code": OTHER_ITEM}])
		so = order(TWO_LINES)
		self.assertEqual(([row.discount_amount for row in so.items], so.net_total), ([10, 0], 280))
		self.assertEqual(order().net_total, 900, "no excluded line")

	def test_excluded_items_of_a_transaction_rule(self) -> None:
		transaction_rule(excluded_items=[{"item_code": OTHER_ITEM}])
		self.assertEqual(order(TWO_LINES).discount_amount, 20, "10% of the 200 not excluded")
		self.assertEqual(order().discount_amount, 100, "nothing excluded: the rule's own discount")

	def test_excluded_items_of_a_transaction_amount_rule(self) -> None:
		transaction_rule(
			rate_or_discount="Discount Amount",
			discount_percentage=0,
			discount_amount=150,
			excluded_items=[{"item_code": ITEM}],
		)
		so = order(TWO_LINES)
		self.assertEqual((so.discount_amount, so.grand_total), (100, 200), "at most the 100 not excluded")

	def test_rules_without_conditions_are_untouched(self) -> None:
		make_rule()
		self.assertEqual(order().net_total, 900)

	def test_skips_a_return_a_deleted_rule_and_an_item_rows_transaction_rule(self) -> None:
		credit: SellingDocument = cast(
			"SellingDocument", frappe.get_doc({"doctype": "Sales Invoice", "is_return": 1})
		)
		self.assertIsNone(rule_conditions.enforce(credit))
		transaction = transaction_rule()
		scheduled = make_rule(discount_schedule=[{"weekday": OTHER_DAY}])
		doc = unsaved_order()
		found: dict[str, list[SellingLine]] = {
			"_Test Deleted Rule": [],
			str(transaction.name): [],
			str(scheduled.name): [],
		}
		with (
			patch.object(rule_conditions, "item_rule_names", return_value=found),
			patch.object(rule_conditions, "transaction_rules", return_value=[]),
			patch.object(as_document(doc), "calculate_taxes_and_totals") as totals,
		):
			rule_conditions.enforce(doc)
		# The scheduled rule is taken off a document with no payment schedule.
		totals.assert_called_once_with()
