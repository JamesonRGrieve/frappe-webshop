# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rule limits (fork) against a real test site: a Pricing Rule's eligibility (segments of customers and customer
groups, excluded groups, new and returning customers) and its discount limits (a cap, an amount spread across
lines, a discounted quantity, fixed-price sets), on Quotations, Sales Orders, Sales Invoices and the webshop
cart."""

import json
from typing import TYPE_CHECKING, Literal, cast
from unittest.mock import patch

import frappe
from erpnext.selling.doctype.sales_order.sales_order import make_sales_invoice
from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order
from frappe.tests.utils import FrappeTestCase
from webshop.patches.add_automatic_rule_limits import execute as run_automatic_rule_limits_patch
from webshop.patches.add_promotional_scheme_limits import execute as run_promotional_scheme_limits_patch
from webshop.patches.add_rule_limits import execute as run_rule_limits_patch
from webshop.patches.cap_discounted_qty_on_every_rule import execute as run_discounted_qty_patch
from webshop.tests.typed_helpers import change_settings
from webshop.webshop.discounts import rule_limits
from webshop.webshop.discounts.applied import applied_rule_names
from webshop.webshop.discounts.coupon_limits import CouponNotEligibleError, rule_uses
from webshop.webshop.discounts.fields import CHEAPEST_FIRST, DEAREST_FIRST, EACH_LINE
from webshop.webshop.discounts.rule_limits import (
	allot,
	automatic_limit,
	cap_free_items,
	capped,
	customer_lineage,
	enforce,
	gave,
	remove,
	round_down,
	spread,
)
from webshop.webshop.discounts.test_coupon_limits import ALICE, make_code, make_customer
from webshop.webshop.doctype.webshop_store.test_coupon_code_store import (
	STORE_A,
	STORE_RESOLVERS,
	StoreCartTestCase,
	apply_in_store,
	make_cart,
	make_coupon,
)

if TYPE_CHECKING:
	from erpnext.accounts.doctype.sales_invoice.sales_invoice import SalesInvoice
	from erpnext.selling.doctype.quotation.quotation import Quotation
	from erpnext.selling.doctype.sales_order.sales_order import SalesOrder
	from frappe.model.document import Document
	from webshop.webshop.discounts.fields import (
		LimitedPricingRule,
		LimitedPromotionalScheme,
		SellingDocument,
		SellingLine,
	)

test_dependencies: list[str] = ["Customer", "Item", "Price List", "Customer Group", "Currency Exchange"]

WAREHOUSE = "_Test Warehouse - _TC"
ITEM, OTHER_ITEM = "_Test Item", "_Test Item 2"
OWN_GROUP, OTHER_GROUP = "_Test Customer Group", "_Test Customer Group 1"

type Line = dict[str, str | float]


def make_rule(**fields: object) -> LimitedPricingRule:
	"""An automatic 10% off _Test Item and _Test Item 2 for _Test Company, with ``fields``."""
	rule = frappe.get_doc(
		{
			"doctype": "Pricing Rule",
			"title": "_Test Rule Limits",
			"apply_on": "Item Code",
			"items": [{"item_code": ITEM}, {"item_code": OTHER_ITEM}],
			"price_or_product_discount": "Price",
			"rate_or_discount": "Discount Percentage",
			"discount_percentage": 10,
			"selling": 1,
			"company": "_Test Company",
			"currency": "INR",
			**fields,
		}
	)
	return cast("LimitedPricingRule", rule.insert())


def unsaved_rule(**fields: object) -> LimitedPricingRule:
	"""A Pricing Rule with ``fields``, never saved: what the pure helpers read."""
	return cast("LimitedPricingRule", frappe.get_doc({"doctype": "Pricing Rule", **fields}))


def unsaved_order(*lines: Line, **fields: object) -> SellingDocument:
	"""A Sales Order with ``lines`` and ``fields``, never saved."""
	order = frappe.get_doc({"doctype": "Sales Order", "items": list(lines), **fields})
	return cast("SellingDocument", order)


def line(item: str, qty: float, price: float) -> Line:
	return {"item_code": item, "qty": qty, "price_list_rate": price, "rate": price, "warehouse": WAREHOUSE}


TWO_LINES = [line(ITEM, 2, 100), line(OTHER_ITEM, 2, 50)]


def order(
	lines: list[Line] | None = None, customer: str = "_Test Customer", submit: bool = False, **fields: object
) -> "SalesOrder":
	"""A Sales Order of ``lines`` (10 x _Test Item at 100 unless given)."""
	so: SalesOrder = make_sales_order(
		customer=customer, item_list=lines or [line(ITEM, 10, 100)], do_not_save=True
	)
	so.update(fields)
	so.insert()
	if submit:
		so.submit()
	return so


def invoice_of(so: "SalesOrder") -> "SalesInvoice":
	invoice = make_sales_invoice(str(so.name))
	invoice.insert()
	return invoice


def unit_discounts(doc: "SalesOrder") -> list[float]:
	return [row.discount_amount for row in doc.items]


def as_document(doc: SellingDocument) -> "Document":
	return cast("Document", doc)


class TestRuleEligibility(FrappeTestCase):
	def setUp(self) -> None:
		frappe.set_user("Administrator")

	def tearDown(self) -> None:
		frappe.db.rollback()

	def test_eligible_customer_groups(self) -> None:
		rule = make_rule(eligible_customer_groups=[{"customer_group": OTHER_GROUP}])
		self.assertEqual(order().net_total, 1000)
		rule.append("eligible_customer_groups", {"customer_group": OWN_GROUP})
		rule.save()
		self.assertEqual(order().net_total, 900)

	def test_a_customer_of_no_group_has_no_lineage(self) -> None:
		self.assertEqual(customer_lineage("_Test No Such Customer"), set())

	def test_group_above_the_customers(self) -> None:
		make_rule(eligible_customer_groups=[{"customer_group": "All Customer Groups"}])
		self.assertEqual(order().net_total, 900)

	def test_segment_of_customers_and_groups(self) -> None:
		make_rule(
			eligible_customers=[{"customer": "_Test Customer"}],
			eligible_customer_groups=[{"customer_group": OTHER_GROUP}],
		)
		self.assertEqual(order().net_total, 900)
		self.assertEqual(order(customer="_Test Customer 1").net_total, 1000)

	def test_excluded_customer_groups(self) -> None:
		make_rule(excluded_customer_groups=[{"customer_group": OWN_GROUP}])
		so = order()
		self.assertEqual((so.net_total, so.items[0].pricing_rules), (1000, ""))

	def test_new_customers_only(self) -> None:
		make_customer(ALICE)
		make_rule(new_customers_only=1)
		first = order(customer=ALICE, submit=True)
		self.assertEqual(first.net_total, 900)
		invoice = invoice_of(first)
		self.assertEqual(invoice.net_total, 900, "the invoice of the first order is that order")
		self.assertEqual(order(customer=ALICE).net_total, 1000)

	def test_minimum_customer_orders(self) -> None:
		make_customer(ALICE)
		make_rule(minimum_customer_orders=1)
		self.assertEqual(order(customer=ALICE, submit=True).net_total, 1000)
		self.assertEqual(order(customer=ALICE).net_total, 900)

	def test_cancelled_order_is_no_order(self) -> None:
		make_customer(ALICE)
		make_rule(minimum_customer_orders=1)
		order(customer=ALICE, submit=True).cancel()
		self.assertEqual(order(customer=ALICE).net_total, 1000)

	def test_coupon_rule_refuses_its_code(self) -> None:
		rule = make_rule(
			apply_on="Transaction",
			items=[],
			coupon_code_based=1,
			excluded_customer_groups=[{"customer_group": OWN_GROUP}],
		)
		make_code("_TRULEGROUP", rule)
		with self.assertRaises(CouponNotEligibleError):
			order(coupon_code="_TRULEGROUP")

	def test_automatic_transaction_rule_taken_off(self) -> None:
		make_rule(apply_on="Transaction", items=[], excluded_customer_groups=[{"customer_group": OWN_GROUP}])
		so = order()
		self.assertEqual(
			(so.additional_discount_percentage, so.discount_amount, so.grand_total), (0, 0, 1000)
		)

	def test_document_without_customer_is_for_no_one(self) -> None:
		make_rule(eligible_customer_groups=[{"customer_group": "All Customer Groups"}])
		self.assertEqual(lead_quotation("_Test Rule Limits Lead").net_total, 100)

	def test_invalid_eligibility(self) -> None:
		with self.assertRaises(frappe.ValidationError):
			make_rule(new_customers_only=1, minimum_customer_orders=2)
		with self.assertRaises(frappe.ValidationError):
			make_rule(rate_or_discount="Rate", rate=50, minimum_customer_orders=1)
		with self.assertRaises(frappe.ValidationError):
			make_rule(rate_or_discount="Rate", rate=50, maximum_use_per_customer=1)

	# per-customer limit on an automatic rule (issue #2)
	def test_automatic_rule_once_per_customer(self) -> None:
		make_customer(ALICE)
		rule = str(make_rule(maximum_use_per_customer=1).name)
		first = order(customer=ALICE, submit=True)
		self.assertEqual(first.net_total, 900)
		self.assertEqual(rule_uses(ALICE, rule), 1)
		second = order(customer=ALICE, submit=True)
		self.assertEqual((second.net_total, second.items[0].pricing_rules), (1000, ""))
		self.assertEqual(rule_uses(ALICE, rule), 1, "an order the rule was taken off is no use of it")
		self.assertEqual(order(customer="_Test Customer").net_total, 900, "another customer still has it")

	def test_automatic_rule_limit_of_several_uses(self) -> None:
		make_customer(ALICE)
		make_rule(maximum_use_per_customer=2)
		order(customer=ALICE, submit=True)
		self.assertEqual(order(customer=ALICE, submit=True).net_total, 900)
		self.assertEqual(order(customer=ALICE).net_total, 1000)

	def test_automatic_rule_draft_holds_no_use(self) -> None:
		make_customer(ALICE)
		make_rule(maximum_use_per_customer=1)
		order(customer=ALICE)
		self.assertEqual(order(customer=ALICE).net_total, 900)

	def test_automatic_rule_cancelled_order_gives_its_use_back(self) -> None:
		make_customer(ALICE)
		rule = str(make_rule(maximum_use_per_customer=1).name)
		order(customer=ALICE, submit=True).cancel()
		self.assertEqual(rule_uses(ALICE, rule), 0)
		self.assertEqual(order(customer=ALICE).net_total, 900)

	def test_automatic_rule_invoice_of_an_order_is_the_orders_use(self) -> None:
		make_customer(ALICE)
		rule = str(make_rule(maximum_use_per_customer=1).name)
		invoice = invoice_of(order(customer=ALICE, submit=True))
		invoice.submit()
		self.assertEqual(invoice.net_total, 900, "the invoice of the order keeps the order's discount")
		self.assertEqual(rule_uses(ALICE, rule), 1)

	def test_automatic_transaction_rule_limit(self) -> None:
		make_customer(ALICE)
		rule = str(make_rule(apply_on="Transaction", items=[], maximum_use_per_customer=1).name)
		self.assertEqual(order(customer=ALICE, submit=True).grand_total, 900)
		self.assertEqual(rule_uses(ALICE, rule), 1)
		so = order(customer=ALICE, submit=True)
		discounts = (so.additional_discount_percentage, so.discount_amount, so.grand_total)
		self.assertEqual(discounts, (0, 0, 1000))
		self.assertEqual(rule_uses(ALICE, rule), 1, "an order the rule was taken off is no use of it")

	def test_coupon_rule_limit_counts_codes_not_applications(self) -> None:
		self.assertEqual(automatic_limit(unsaved_rule(coupon_code_based=1, maximum_use_per_customer=1)), 0)
		self.assertEqual(automatic_limit(unsaved_rule(coupon_code_based=0, maximum_use_per_customer=2)), 2)

	def test_automatic_rule_limit_needs_a_customer(self) -> None:
		make_rule(maximum_use_per_customer=1)
		self.assertEqual(lead_quotation("_Test Rule Use Lead").net_total, 100)

	def test_automatic_rule_limit_patch(self) -> None:
		run_automatic_rule_limits_patch()
		depends_on = frappe.db.get_value(
			"Custom Field", {"dt": "Pricing Rule", "fieldname": "maximum_use_per_customer"}, "depends_on"
		)
		self.assertFalse(depends_on)


def lead_quotation(lead_name: str) -> "Quotation":
	"""A Quotation of one _Test Item at 100 to a new Lead: a document without a customer."""
	lead = frappe.get_doc({"doctype": "Lead", "lead_name": lead_name}).insert()
	quotation = frappe.get_doc(
		{
			"doctype": "Quotation",
			"quotation_to": "Lead",
			"party_name": lead.name,
			"company": "_Test Company",
			"items": [line(ITEM, 1, 100)],
		}
	)
	return cast("Quotation", quotation.insert())


def make_scheme(**fields: object) -> LimitedPromotionalScheme:
	"""An automatic Promotional Scheme for _Test Company: 10% off 1 to 9 units of _Test Item, 20% off 10 or more."""
	scheme = frappe.get_doc(
		{
			"doctype": "Promotional Scheme",
			"name": "_Test Rule Limits Scheme",
			"apply_on": "Item Code",
			"items": [{"item_code": ITEM}],
			"selling": 1,
			"company": "_Test Company",
			"currency": "INR",
			"price_discount_slabs": [
				{"rule_description": "10%", "min_qty": 1, "max_qty": 9, "discount_percentage": 10},
				{"rule_description": "20%", "min_qty": 10, "discount_percentage": 20},
			],
			**fields,
		}
	)
	return cast("LimitedPromotionalScheme", scheme.insert())


def scheme_rules(scheme: LimitedPromotionalScheme) -> list["LimitedPricingRule"]:
	names = frappe.get_all("Pricing Rule", filters={"promotional_scheme": scheme.name}, pluck="name")
	return [cast("LimitedPricingRule", frappe.get_doc("Pricing Rule", name)) for name in names]


class TestSchemeLimits(FrappeTestCase):
	"""Issue #5: a Promotional Scheme's eligibility and per-customer limit, on the rules it makes."""

	def setUp(self) -> None:
		frappe.set_user("Administrator")

	def tearDown(self) -> None:
		frappe.db.rollback()

	def test_scheme_rules_take_its_limits(self) -> None:
		make_customer(ALICE)
		scheme = make_scheme(
			eligible_customers=[{"customer": ALICE}],
			excluded_customer_groups=[{"customer_group": OTHER_GROUP}],
			minimum_customer_orders=2,
			maximum_use_per_customer=3,
		)
		rules = scheme_rules(scheme)
		self.assertEqual(len(rules), 2)
		for rule in rules:
			self.assertEqual([row.customer for row in rule.eligible_customers], [ALICE])
			self.assertEqual([row.customer_group for row in rule.excluded_customer_groups], [OTHER_GROUP])
			self.assertEqual((rule.minimum_customer_orders, rule.maximum_use_per_customer), (2, 3))
		scheme.reload()
		scheme.eligible_customers = []
		scheme.maximum_use_per_customer = 0
		scheme.save()
		for rule in scheme_rules(scheme):
			self.assertEqual((rule.eligible_customers, rule.maximum_use_per_customer), ([], 0))
			self.assertEqual(rule.minimum_customer_orders, 2)

	def test_scheme_eligibility(self) -> None:
		make_customer(ALICE)
		make_scheme(eligible_customers=[{"customer": ALICE}])
		self.assertEqual(order([line(ITEM, 5, 100)], customer=ALICE).net_total, 450)
		self.assertEqual(order([line(ITEM, 5, 100)]).net_total, 500, "not for another customer")

	def test_scheme_limit_counts_any_of_its_rules(self) -> None:
		make_customer(ALICE)
		scheme = make_scheme(maximum_use_per_customer=1)
		self.assertEqual(order([line(ITEM, 5, 100)], customer=ALICE, submit=True).net_total, 450)
		bigger = order(customer=ALICE, submit=True)
		self.assertEqual(bigger.net_total, 1000, "the other slab's rule shares the scheme's one use")
		for rule in scheme_rules(scheme):
			self.assertEqual(rule_uses(ALICE, str(rule.name)), 1)
		self.assertEqual(order(customer="_Test Customer").net_total, 800, "another customer still has it")

	def test_a_plain_rules_limit_is_its_own(self) -> None:
		make_customer(ALICE)
		make_scheme(maximum_use_per_customer=1)
		rule = make_rule(maximum_use_per_customer=1, apply_on="Item Code", items=[{"item_code": OTHER_ITEM}])
		order([line(ITEM, 5, 100)], customer=ALICE, submit=True)
		self.assertEqual(rule_uses(ALICE, str(rule.name)), 0)
		self.assertEqual(order([line(OTHER_ITEM, 2, 50)], customer=ALICE).net_total, 90)

	def test_promotional_scheme_limits_patch(self) -> None:
		run_promotional_scheme_limits_patch()
		fields = frappe.get_all("Custom Field", filters={"dt": "Promotional Scheme"}, pluck="fieldname")
		for fieldname in ("maximum_use_per_customer", "eligible_customers", "new_customers_only"):
			self.assertIn(fieldname, fields)


class TestRuleAllotment(FrappeTestCase):
	def setUp(self) -> None:
		frappe.set_user("Administrator")

	def tearDown(self) -> None:
		frappe.db.rollback()

	def test_unlimited_rule_is_erpnexts(self) -> None:
		make_rule()
		so = order(TWO_LINES)
		self.assertEqual((unit_discounts(so), so.net_total), ([10, 5], 270))

	def test_cap_on_lines(self) -> None:
		make_rule(maximum_discount_amount=15)
		so = order(TWO_LINES)
		self.assertEqual((unit_discounts(so), so.net_total), ([5, 2.5], 285))

	def test_cap_on_a_transaction_rule(self) -> None:
		make_rule(apply_on="Transaction", items=[], maximum_discount_amount=50)
		so = order()
		self.assertEqual((so.discount_amount, so.grand_total), (50, 950))

	def test_discounted_quantity(self) -> None:
		rule = make_rule(maximum_discounted_qty=2, discounted_qty_order=CHEAPEST_FIRST)
		self.assertEqual(order(TWO_LINES).net_total, 290)
		nets: tuple[tuple[Literal["Dearest First", "Each Line"], int], ...] = (
			(DEAREST_FIRST, 280),
			(EACH_LINE, 270),
		)
		for units, net in nets:
			rule.discounted_qty_order = units
			rule.save()
			self.assertEqual(order(TWO_LINES).net_total, net, units)
		rule.discounted_qty_order = EACH_LINE
		rule.maximum_discounted_qty = 1
		rule.save()
		self.assertEqual(unit_discounts(order(TWO_LINES)), [5, 2.5])

	def test_discounted_quantity_on_a_transaction_rule(self) -> None:
		# Issue #6: 10% of at most 2 units: the dearest (2 x 100), the cheapest (2 x 50), or 2 of each line.
		rule = make_rule(
			apply_on="Transaction", items=[], maximum_discounted_qty=2, discounted_qty_order=DEAREST_FIRST
		)
		offs: tuple[tuple[Literal["Dearest First", "Cheapest First", "Each Line"], int], ...] = (
			(DEAREST_FIRST, 20),
			(CHEAPEST_FIRST, 10),
			(EACH_LINE, 30),
		)
		for units, off in offs:
			rule.discounted_qty_order = units
			rule.save()
			so = order(TWO_LINES)
			self.assertEqual((so.discount_amount, so.grand_total), (off, 300 - off), units)

	# The free units are a second line of the same item.
	@change_settings("Selling Settings", {"allow_multiple_items": 1})
	def test_discounted_quantity_on_a_free_item_rule(self) -> None:
		# Issue #6: buy 1, get 1 free (recursive: one per unit bought) gives at most 3 free units.
		rule = make_rule(
			price_or_product_discount="Product",
			same_item=1,
			free_qty=1,
			is_recursive=1,
			recurse_for=1,
			discount_percentage=0,
			maximum_discounted_qty=3,
			discounted_qty_order=CHEAPEST_FIRST,
		)
		so = order([line(ITEM, 5, 100)])
		self.assertEqual(sum(row.qty for row in so.items if row.is_free_item), 3)
		self.assertFalse(rule.discounted_qty_order, "no unit order on a free-item rule")

	def test_cap_free_items_drops_lines_past_the_cap(self) -> None:
		rule = unsaved_rule(name="_T-Free", maximum_discounted_qty=2)
		applied = '["_T-Free"]'
		doc = unsaved_order(
			{
				"item_code": ITEM,
				"qty": 2,
				"is_free_item": 1,
				"pricing_rules": applied,
				"conversion_factor": 1,
			},
			{"item_code": ITEM, "qty": 1, "is_free_item": 1, "pricing_rules": applied},
			{"item_code": ITEM, "qty": 4, "pricing_rules": applied},
		)
		self.assertTrue(cap_free_items(rule, doc))
		self.assertEqual([row.qty for row in doc.items], [2, 4])
		self.assertFalse(cap_free_items(rule, doc))

	def test_spread_amount(self) -> None:
		rule = make_rule(rate_or_discount="Discount Amount", discount_amount=30, spread_discount_amount=30)
		self.assertEqual((rule.discount_amount, rule.discount_percentage), (0, 0), "it replaces the rule's")
		so = order(TWO_LINES)
		self.assertEqual((unit_discounts(so), so.net_total), ([10, 5], 270))

	def test_spread_amount_at_most_the_lines(self) -> None:
		make_rule(spread_discount_amount=500)
		self.assertEqual(order(TWO_LINES).net_total, 0)

	def test_spread_amount_with_a_discounted_quantity(self) -> None:
		make_rule(spread_discount_amount=30, maximum_discounted_qty=2, discounted_qty_order=DEAREST_FIRST)
		so = order(TWO_LINES)
		self.assertEqual((unit_discounts(so), so.net_total), ([15, 0], 270))

	def test_fixed_price_set(self) -> None:
		rule = make_rule(
			discount_percentage=0,
			fixed_price_set_qty=3,
			fixed_price_set_price=200,
			fixed_price_set_order=CHEAPEST_FIRST,
		)
		self.assertEqual(order(TWO_LINES).net_total, 300, "the cheapest three are worth 200: nothing off")
		rule.fixed_price_set_order = DEAREST_FIRST
		rule.save()
		so = order(TWO_LINES)
		self.assertEqual((unit_discounts(so), so.net_total), ([20, 5], 250))

	def test_repeated_fixed_price_sets(self) -> None:
		rule = make_rule(
			discount_percentage=0,
			fixed_price_set_qty=2,
			fixed_price_set_price=120,
			fixed_price_set_order=DEAREST_FIRST,
		)
		self.assertEqual(order(TWO_LINES).net_total, 220, "one set of the two dearest")
		rule.fixed_price_set_repeat = 1
		rule.save()
		self.assertEqual(order(TWO_LINES).net_total, 240, "two sets")

	def test_every_selling_document(self) -> None:
		make_rule(maximum_discount_amount=15)
		for doctype in ("Quotation", "Sales Invoice"):
			doc = frappe.get_doc(
				{
					"doctype": doctype,
					"company": "_Test Company",
					"customer": "_Test Customer",
					"party_name": "_Test Customer",
					"debit_to": "Debtors - _TC",
					"items": TWO_LINES,
				}
			)
			self.assertEqual(doc.insert().get("net_total"), 285, doctype)

	def test_invalid_limits(self) -> None:
		invalid: list[dict[str, object]] = [
			{"maximum_discounted_qty": 2},
			{"apply_on": "Transaction", "items": [], "spread_discount_amount": 5},
			{
				"fixed_price_set_qty": 2,
				"fixed_price_set_price": 10,
				"fixed_price_set_order": CHEAPEST_FIRST,
				"spread_discount_amount": 5,
			},
			{
				"apply_on": "Transaction",
				"items": [],
				"rate_or_discount": "Discount Amount",
				"discount_amount": 10,
				"maximum_discounted_qty": 2,
				"discounted_qty_order": EACH_LINE,
			},
			{"apply_on": "Transaction", "items": [], "fixed_price_set_qty": 2},
			{
				"price_or_product_discount": "Product",
				"free_item": ITEM,
				"free_qty": 1,
				"maximum_discount_amount": 5,
			},
			{"fixed_price_set_qty": 3, "fixed_price_set_price": 10},
			{
				"fixed_price_set_qty": 2.5,
				"fixed_price_set_price": 10,
				"fixed_price_set_order": CHEAPEST_FIRST,
			},
			{"rate_or_discount": "Rate", "rate": 50, "maximum_discount_amount": 5},
		]
		for fields in invalid:
			with self.assertRaises(frappe.ValidationError, msg=str(fields)):
				make_rule(**fields)

	def test_pure_arithmetic(self) -> None:
		self.assertEqual(round_down(8.3333, 2), 8.33)
		self.assertEqual(round_down(4.999999999999, 2), 5.0)
		self.assertEqual(spread(30, [200, 100]), [20, 10])
		self.assertEqual(spread(30, [0, 0]), [0.0, 0.0])
		self.assertEqual(spread(500, [200, 100]), [200, 100])
		self.assertEqual(capped([20, 10], 15), [10, 5])
		self.assertEqual(capped([20, 10], 0), [20, 10])

	def test_patch_is_idempotent(self) -> None:
		run_rule_limits_patch()
		run_rule_limits_patch()
		run_discounted_qty_patch()
		self.assertEqual(
			frappe.db.get_value(
				"Custom Field", {"dt": "Pricing Rule", "fieldname": "maximum_discounted_qty"}, "depends_on"
			)
			or "",
			"",
			"shown on every rule (issue #6)",
		)
		meta = frappe.get_meta("Pricing Rule")
		for field in ("eligible_customer_groups", "maximum_discount_amount", "fixed_price_set_qty"):
			self.assertTrue(meta.has_field(field), field)
		self.assertEqual(
			frappe.db.count("Custom Field", {"dt": "Pricing Rule", "fieldname": "minimum_customer_orders"}), 1
		)


class TestRuleEnforcement(FrappeTestCase):
	def setUp(self) -> None:
		frappe.set_user("Administrator")

	def tearDown(self) -> None:
		frappe.db.rollback()

	def test_eligible_transaction_rule_kept(self) -> None:
		make_rule(apply_on="Transaction", items=[], eligible_customer_groups=[{"customer_group": OWN_GROUP}])
		so = order()
		self.assertEqual((so.additional_discount_percentage, so.grand_total), (10, 900))

	def test_transaction_amount_rule_taken_off(self) -> None:
		make_rule(
			apply_on="Transaction",
			items=[],
			rate_or_discount="Discount Amount",
			discount_percentage=0,
			discount_amount=100,
			excluded_customer_groups=[{"customer_group": OWN_GROUP}],
		)
		so = order()
		self.assertEqual((so.discount_amount, so.grand_total), (0, 1000))

	def test_gave(self) -> None:
		amount = unsaved_rule(rate_or_discount="Discount Amount", discount_amount=100)
		self.assertTrue(gave(amount, unsaved_order(discount_amount=100)))
		self.assertFalse(gave(amount, unsaved_order(discount_amount=100, additional_discount_percentage=5)))
		self.assertFalse(
			gave(unsaved_rule(rate_or_discount="Rate", rate=10), unsaved_order(discount_amount=10))
		)

	def test_allot_without_paid_lines(self) -> None:
		doc = unsaved_order({"item_code": ITEM, "is_free_item": 1, "qty": 1}, {"item_code": ITEM, "qty": 0})
		self.assertFalse(allot(unsaved_rule(), doc.items))

	def test_skips_a_deleted_rule_and_an_item_rows_transaction_rule(self) -> None:
		# Neither reaches a real document: a rule deleted after ERPNext applied it, and a transaction rule's name on
		# a line. A third, ineligible rule is taken off a document with no payment schedule.
		transaction = make_rule(apply_on="Transaction", items=[], title="_Test Rule Limits Transaction")
		ineligible = make_rule(excluded_customer_groups=[{"customer_group": OWN_GROUP}])
		doc = unsaved_order(customer="_Test Customer")
		found: dict[str, list[SellingLine]] = {
			"_Test Deleted Rule": [],
			str(transaction.name): [],
			str(ineligible.name): [],
		}
		with (
			patch.object(rule_limits, "item_rule_names", return_value=found),
			patch.object(rule_limits, "transaction_rules", return_value=[]),
			patch.object(as_document(doc), "calculate_taxes_and_totals") as totals,
		):
			enforce(doc)
		totals.assert_called_once_with()

	def test_remove_reapplies_the_other_rules(self) -> None:
		taken, kept = make_rule(title="_Test Rule Limits Taken"), make_rule(title="_Test Rule Limits Kept")
		# A product rule left on the line gives no price discount, so it is kept but not reapplied.
		product = make_rule(
			title="_Test Rule Limits Product", price_or_product_discount="Product", same_item=1, free_qty=1
		)
		doc = unsaved_order(
			{
				"item_code": ITEM,
				"qty": 1,
				"price_list_rate": 100,
				"rate": 80,
				"uom": "Nos",
				"conversion_factor": 1,
				"pricing_rules": json.dumps([taken.name, kept.name, product.name]),
			},
			{
				"item_code": OTHER_ITEM,
				"qty": 1,
				"is_free_item": 1,
				"pricing_rules": json.dumps([taken.name]),
			},
			currency="INR",
		)
		paid, free = doc.items
		remove(taken, [paid, free], doc)
		self.assertEqual(doc.items, [paid])
		self.assertEqual(paid.discount_percentage, 10)
		self.assertEqual(applied_rule_names(paid.pricing_rules), [kept.name, product.name])

	def test_order_without_a_limited_quantity_is_cleared(self) -> None:
		rule = make_rule(discounted_qty_order=CHEAPEST_FIRST)
		self.assertFalse(rule.discounted_qty_order)


class TestCartRuleLimits(StoreCartTestCase):
	def cart_line(self) -> "SellingLine":
		"""The first line of CART_USER's cart on store A's host."""
		with patch(STORE_RESOLVERS[0], return_value=STORE_A), patch(STORE_RESOLVERS[1], return_value=STORE_A):
			frappe.local.shopping_cart_settings = None
			make_cart(STORE_A)
		frappe.set_user("Administrator")
		cart = cast("SellingDocument", frappe.get_last_doc("Quotation", {"order_type": "Shopping Cart"}))
		return cart.items[0]

	def test_cart_leaves_out_a_rule_for_other_groups(self) -> None:
		rule = make_rule(eligible_customer_groups=[{"customer_group": OTHER_GROUP}])
		self.assertEqual(self.cart_line().discount_amount, 0)
		rule.append("eligible_customer_groups", {"customer_group": OWN_GROUP})
		rule.save()
		self.assertEqual(self.cart_line().discount_amount, 1)

	def test_cart_refuses_a_code_for_other_groups(self) -> None:
		rule = make_rule(
			apply_on="Transaction",
			items=[],
			coupon_code_based=1,
			eligible_customer_groups=[{"customer_group": OTHER_GROUP}],
		)
		code = make_coupon("_TCARTGROUP", STORE_A)
		code.pricing_rule = str(rule.name)
		code.save()
		with self.assertRaises(CouponNotEligibleError):
			apply_in_store(STORE_A, "_TCARTGROUP")
