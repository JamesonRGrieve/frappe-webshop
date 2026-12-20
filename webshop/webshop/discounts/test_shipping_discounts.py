# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shipping discounts (fork) against a real test site: free shipping, a percentage or amount off the Shipping
Rule's charge, its cap and maximum charge, limits to shipping rules, destinations and items, applied when ERPNext's
pricing applies the rule (automatic, by coupon code, item rules) — on Sales Orders and in the webshop cart."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol, cast
from unittest.mock import patch

import frappe
from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order
from frappe.tests.utils import FrappeTestCase
from frappe.utils.data import add_days, nowdate
from webshop.webshop.discounts.shipping import (
	ShippingItems,
	charge_without,
	discount_off,
	discounted_charge,
	ships_to,
)
from webshop.webshop.discounts.test_rule_limits import unsaved_order, unsaved_rule
from webshop.webshop.doctype.webshop_store.test_coupon_code_store import (
	CART_USER,
	STORE_A,
	STORE_RESOLVERS,
	StoreCartTestCase,
	make_cart,
)
from webshop.webshop.shopping_cart.cart import apply_shipping_rule

if TYPE_CHECKING:
	from erpnext.selling.doctype.sales_order.sales_order import SalesOrder
	from frappe.model.document import Document
	from webshop.webshop.discounts.fields import LimitedPricingRule, SellingDocument, SellingLine
	from webshop.webshop.doctype.webshop_shipping_discount_zone.webshop_shipping_discount_zone import (
		WebshopShippingDiscountZone,
	)

test_dependencies: list[str] = ["Customer", "Item", "Price List", "Customer Group", "Currency Exchange"]

COMPANY = "_Test Company"  # ERPNext's test company, in INR
SHIPPING_ACCOUNT = "_Test Account Shipping Charges - _TC"
FLAT, BANDED, OTHER = (
	"_Test Webshop Flat Shipping",
	"_Test Webshop Banded Shipping",
	"_Test Webshop Other Shipping",
)
FLAT_CHARGE = 50
# The selling documents a shipping discount is written on (a POS Invoice carries no shipping rule's charge here).
SHIPPING_DOCTYPES = ("Quotation", "Sales Order", "Sales Invoice")


type Band = tuple[float, float, float]
type Line = dict[str, str | float]


class ChargeRow(Protocol):
	"""A row of a selling document's taxes and charges."""

	tax_amount: float
	account_head: str
	charge_type: str


@dataclass(frozen=True)
class FakeShippingRule:
	"""A Shipping Rule as the discount reads it, with its charge by net total or weight the value itself."""

	name: str | None = None
	shipping_rule_type: str = "Selling"
	calculate_based_on: str = "Fixed"
	shipping_amount: float = 0.0

	def get_shipping_amount_from_rules(self, value: float, /) -> float:
		return value


def make_shipping_rule(
	name: str, based_on: str = "Fixed", amount: float = FLAT_CHARGE, bands: "Sequence[Band]" = ()
) -> "Document":
	if frappe.db.exists("Shipping Rule", name):
		return frappe.get_doc("Shipping Rule", name)
	return frappe.get_doc(
		{
			"doctype": "Shipping Rule",
			"label": name,
			"shipping_rule_type": "Selling",
			"company": COMPANY,
			"account": SHIPPING_ACCOUNT,
			"cost_center": "_Test Cost Center - _TC",
			"calculate_based_on": based_on,
			"shipping_amount": amount,
			"conditions": [
				{"from_value": low, "to_value": high, "shipping_amount": charge}
				for low, high, charge in bands
			],
		}
	).insert()


def make_rule(shipping_discount: str, value: float = 0, **fields: object) -> LimitedPricingRule:
	rule = frappe.get_doc(
		{
			"doctype": "Pricing Rule",
			"title": "_Test Shipping Discount",
			"apply_on": "Transaction",
			"price_or_product_discount": "Price",
			"rate_or_discount": "Discount Percentage",
			"discount_percentage": 0,
			"selling": 1,
			"company": COMPANY,
			"currency": "INR",
			"shipping_discount": shipping_discount,
			"shipping_discount_value": value,
			**fields,
		}
	)
	return cast("LimitedPricingRule", rule.insert())


def shipping_charge(doc: "Document") -> float:
	"""The Shipping Rule's charge row (an item tax template may add another row on the same account)."""
	return next(
		row.tax_amount
		for row in cast("list[ChargeRow]", doc.get("taxes"))
		if row.account_head == SHIPPING_ACCOUNT and row.charge_type == "Actual"
	)


def order(shipping_rule: str = FLAT, items: list[Line] | None = None, **fields: object) -> "SalesOrder":
	"""A Sales Order of _Test Customer's (10 x _Test Item at 100 unless ``items``) shipped by ``shipping_rule``."""
	so: SalesOrder = make_sales_order(do_not_save=True, **({"item_list": items} if items else {}))
	so.shipping_rule = shipping_rule
	so.update(fields)
	so.insert()
	return so


class TestShippingDiscounts(FrappeTestCase):
	def setUp(self) -> None:
		frappe.set_user("Administrator")
		make_shipping_rule(FLAT)
		make_shipping_rule(OTHER)
		# 0 to 999 costs 30 to ship, 1000 and over 100
		make_shipping_rule(BANDED, "Net Total", bands=[(0, 999, 30), (1000, 0, 100)])

	def tearDown(self) -> None:
		frappe.db.rollback()

	def test_no_discount_keeps_the_charge(self) -> None:
		self.assertEqual(shipping_charge(order()), FLAT_CHARGE)

	def test_free_shipping(self) -> None:
		make_rule("Free Shipping")
		so = order()
		self.assertEqual(shipping_charge(so), 0)
		self.assertEqual(so.grand_total, so.net_total)

	def test_percentage_and_its_cap(self) -> None:
		rule = make_rule("Percentage", 50)
		self.assertEqual(shipping_charge(order()), 25)
		rule.shipping_discount_cap = 10
		rule.save()
		self.assertEqual(shipping_charge(order()), 40)

	def test_amount_never_below_nothing(self) -> None:
		rule = make_rule("Amount", 20)
		self.assertEqual(shipping_charge(order()), 30)
		rule.shipping_discount_value = 80
		rule.save()
		self.assertEqual(shipping_charge(order()), 0)

	def test_maximum_shipping_charge(self) -> None:
		rule = make_rule("Free Shipping", max_shipping_charge=40)
		self.assertEqual(shipping_charge(order()), FLAT_CHARGE)
		rule.max_shipping_charge = 60
		rule.save()
		self.assertEqual(shipping_charge(order()), 0)

	def test_limited_to_shipping_rules(self) -> None:
		make_rule("Free Shipping", shipping_discount_rules=[{"shipping_rule": OTHER}])
		self.assertEqual(shipping_charge(order(FLAT)), FLAT_CHARGE)
		self.assertEqual(shipping_charge(order(OTHER)), 0)

	def test_limited_to_zones(self) -> None:
		address = frappe.get_doc(
			{
				"doctype": "Address",
				"address_title": "_Test Shipping Discount Address",
				"address_type": "Shipping",
				"address_line1": "1 Test Street",
				"city": "Kochi",
				"state": "Kerala",
				"country": "India",
				"links": [{"link_doctype": "Customer", "link_name": "_Test Customer"}],
			}
		).insert()
		rule = make_rule("Free Shipping", shipping_discount_zones=[{"country": "India", "state": "goa"}])
		self.assertEqual(shipping_charge(order(shipping_address_name=address.name)), FLAT_CHARGE)
		self.assertEqual(shipping_charge(order()), FLAT_CHARGE)  # no address: in no zone
		rule.shipping_discount_zones[0].state = "KERALA"
		rule.save()
		self.assertEqual(shipping_charge(order(shipping_address_name=address.name)), 0)
		rule.shipping_discount_zones[0].state = None
		rule.save()
		self.assertEqual(shipping_charge(order(shipping_address_name=address.name)), 0)

	def test_limited_to_items_discounts_their_share(self) -> None:
		make_rule("Free Shipping", shipping_discount_items=[{"item_code": "_Test Item"}])
		lines: list[Line] = [
			{"item_code": "_Test Item", "qty": 10, "rate": 100, "warehouse": "_Test Warehouse - _TC"},
			{"item_code": "_Test Item 2", "qty": 5, "rate": 100, "warehouse": "_Test Warehouse - _TC"},
		]
		# 1500 costs 100; the other items alone (500) 30: _Test Item's 70 is free
		self.assertEqual(shipping_charge(order(BANDED, lines)), 30)
		# only _Test Item: free; only the other item: nothing off
		self.assertEqual(shipping_charge(order(BANDED, lines[:1])), 0)
		self.assertEqual(shipping_charge(order(BANDED, lines[1:])), 30)

	def test_limited_to_item_groups(self) -> None:
		make_rule("Free Shipping", shipping_discount_items=[{"item_group": "All Item Groups"}])
		self.assertEqual(shipping_charge(order()), 0)

	def test_coupon_rule_needs_its_code(self) -> None:
		rule = make_rule("Free Shipping", coupon_code_based=1)
		frappe.get_doc(
			{
				"doctype": "Coupon Code",
				"coupon_name": "_TFREESHIP",
				"coupon_code": "_TFREESHIP",
				"coupon_type": "Promotional",
				"pricing_rule": rule.name,
			}
		).insert()
		self.assertEqual(shipping_charge(order()), FLAT_CHARGE)
		self.assertEqual(shipping_charge(order(coupon_code="_TFREESHIP")), 0)

	def test_rule_conditions_must_be_met(self) -> None:
		make_rule("Free Shipping", min_amt=5000)
		self.assertEqual(shipping_charge(order()), FLAT_CHARGE)

	def test_disabled_rule_gives_nothing(self) -> None:
		make_rule("Free Shipping", disable=1)
		self.assertEqual(shipping_charge(order()), FLAT_CHARGE)

	def test_largest_discount_alone(self) -> None:
		make_rule("Percentage", 20)
		make_rule("Amount", 30)
		self.assertEqual(shipping_charge(order()), 20)

	def test_item_rule_applied_to_an_item(self) -> None:
		make_rule("Free Shipping", apply_on="Item Code", items=[{"item_code": "_Test Item"}])
		self.assertEqual(shipping_charge(order()), 0)
		other: list[Line] = [
			{"item_code": "_Test Item 2", "qty": 1, "rate": 100, "warehouse": "_Test Warehouse - _TC"}
		]
		self.assertEqual(shipping_charge(order(items=other)), FLAT_CHARGE)

	def test_discount_value_fits_its_kind(self) -> None:
		for kind, value in (("Percentage", 0), ("Percentage", 150), ("Amount", 0)):
			with self.assertRaises(frappe.ValidationError):
				make_rule(kind, value)
		self.assertEqual(make_rule("Free Shipping", 5).shipping_discount_value, 0)

	def test_every_selling_document(self) -> None:
		make_rule("Free Shipping")
		for doctype in SHIPPING_DOCTYPES:
			doc = frappe.get_doc(
				{
					"doctype": doctype,
					"company": COMPANY,
					"customer": "_Test Customer",
					"party_name": "_Test Customer",
					"debit_to": "Debtors - _TC",
					"delivery_date": add_days(nowdate(), 10),
					"shipping_rule": FLAT,
					"items": [
						{
							"item_code": "_Test Item",
							"qty": 1,
							"rate": 100,
							"warehouse": "_Test Warehouse - _TC",
						}
					],
				}
			).insert()
			self.assertEqual(shipping_charge(doc), 0, doctype)


class NoItems(ShippingItems):
	"""A shipping discount's items that include none of the document's lines."""

	def __init__(self) -> None:
		super().__init__([])

	def includes(self, item_code: str | None) -> bool:
		return False


def zone(country: str, state: str = "") -> "WebshopShippingDiscountZone":
	shipping_zone = frappe.get_doc(
		{"doctype": "Webshop Shipping Discount Zone", "country": country, "state": state}
	)
	return cast("WebshopShippingDiscountZone", shipping_zone)


class TestShippingDiscountEdges(FrappeTestCase):
	"""The branches no Sales Order reaches through ERPNext's pricing: a buying rule or no charge, a discount kind
	set outside validation, a document with no shipping address, and the charge for the other lines by net total,
	by net weight and in another currency."""

	def test_buying_rule_or_no_charge_kept(self) -> None:
		buying, selling = FakeShippingRule(shipping_rule_type="Buying"), FakeShippingRule()
		self.assertEqual(discounted_charge(buying, unsaved_order(), 50), 50)
		self.assertEqual(discounted_charge(selling, unsaved_order(), 0), 0)

	def test_unknown_discount_kind_gives_nothing(self) -> None:
		rule = unsaved_rule(shipping_discount="Something else", shipping_discount_value=10)
		self.assertEqual(discount_off(rule, FakeShippingRule(name=FLAT), unsaved_order(), 50.0), 0.0)

	def test_no_shipping_address_ships_nowhere(self) -> None:
		self.assertFalse(ships_to([zone("Canada")], unsaved_order()))

	def test_a_line_with_no_item_is_not_included(self) -> None:
		items = ShippingItems([])
		self.assertFalse(items.includes(None))
		self.assertFalse(items.includes(""))

	def test_charge_without_by_net_total_and_weight(self) -> None:
		doc = unsaved_order(
			{"item_code": "A", "base_net_amount": 30, "total_weight": 2},
			{"item_code": "B", "base_net_amount": 20, "total_weight": 3},
			currency="INR",
			company=COMPANY,
		)
		by_total = FakeShippingRule(calculate_based_on="Net Total")
		by_weight = FakeShippingRule(calculate_based_on="Net Weight")
		self.assertEqual(charge_without(by_total, doc, NoItems()), 50)
		self.assertEqual(charge_without(by_weight, doc, NoItems()), 5)

	def test_charge_without_in_the_documents_currency(self) -> None:
		doc = unsaved_order({"item_code": "A"}, currency="USD", company=COMPANY, conversion_rate=3)
		fixed = FakeShippingRule(calculate_based_on="Fixed", shipping_amount=100)
		self.assertEqual(charge_without(fixed, doc, NoItems()), 33.33)

	def test_charge_without_on_a_hooked_basis_asks_the_hook(self) -> None:
		doc = unsaved_order({"item_code": "A"}, {"item_code": "B"}, currency="INR", company=COMPANY)
		calls: list[list[SellingLine]] = []

		def charge_for_lines(_rule: object, _doc: SellingDocument, priced: "list[SellingLine]") -> float:
			calls.append(priced)
			return 12.5

		for basis in ("Table Rate", "Carrier Rate"):
			rule = FakeShippingRule(name="R", calculate_based_on=basis, shipping_amount=999)
			with (
				patch("frappe.get_hooks", return_value=["shipping.charge_for_lines"]),
				patch("frappe.get_attr", return_value=charge_for_lines),
			):
				self.assertEqual(charge_without(rule, doc, NoItems()), 12.5)
		self.assertEqual(calls, [doc.items, doc.items])

	def test_charge_without_on_a_hooked_basis_without_the_hook_refuses(self) -> None:
		doc = unsaved_order({"item_code": "A"}, currency="INR", company=COMPANY)
		rule = FakeShippingRule(name="R", calculate_based_on="Table Rate", shipping_amount=999)
		with patch("frappe.get_hooks", return_value=[]), self.assertRaises(frappe.ValidationError):
			charge_without(rule, doc, NoItems())


class TestCartShippingDiscount(StoreCartTestCase):
	def test_cart_charges_discounted_shipping(self) -> None:
		make_shipping_rule(FLAT)
		make_rule("Percentage", 50)
		with patch(STORE_RESOLVERS[0], return_value=STORE_A), patch(STORE_RESOLVERS[1], return_value=STORE_A):
			frappe.local.shopping_cart_settings = None
			make_cart(STORE_A)
			apply_shipping_rule(FLAT)
		frappe.set_user("Administrator")
		cart = frappe.get_last_doc("Quotation", {"contact_email": CART_USER, "order_type": "Shopping Cart"})
		self.assertEqual(shipping_charge(cart), FLAT_CHARGE / 2)
