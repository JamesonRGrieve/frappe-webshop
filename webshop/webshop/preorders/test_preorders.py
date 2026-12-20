# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pre-orders (fork, issue #7) against a real test site: an out-of-stock item that allows it sells as a pre-order
(marked for the product page and cards, its cart lines flagged with the expected date), an in-stock or non-stock
item doesn't, a variant follows its template, and checkout skips the stock check for a pre-order line only."""

from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils.data import add_days, getdate, nowdate
from webshop.patches.add_preorders import execute as run_preorders_patch
from webshop.webshop.doctype.webshop_store.test_coupon_code_store import website_item_of
from webshop.webshop.preorders import preorder
from webshop.webshop.preorders.fields import LINE_DOCTYPES
from webshop.webshop.preorders.preorder import flag_preorder_lines, is_preorder, mark_preorder, preorder_terms
from webshop.webshop.product_data_engine.query import ProductQuery
from webshop.webshop.shopping_cart import cart
from webshop.webshop.shopping_cart.product_info import get_product_info_for_website

if TYPE_CHECKING:
	from erpnext.selling.doctype.quotation.quotation import Quotation

test_dependencies: list[str] = ["Item", "Price List", "Customer Group"]

ITEM = "_Test Item"
EXPECTED = getdate(add_days(nowdate(), 30))


def stock(in_stock: int, is_stock_item: int = 1) -> SimpleNamespace:
	"""What ``get_web_item_qty_in_stock`` answers."""
	return SimpleNamespace(in_stock=in_stock, stock_qty=in_stock, is_stock_item=is_stock_item)


class TestPreorders(FrappeTestCase):
	def setUp(self) -> None:
		frappe.set_user("Administrator")
		run_preorders_patch()
		settings = frappe.get_doc("Webshop Settings")
		settings.update(
			{
				"enabled": 1,
				"company": "_Test Company",
				"default_customer_group": "_Test Customer Group",
				"quotation_series": "_T-Quotation-",
				"price_list": "_Test Price List India",
				"show_price": 0,
				"show_stock_availability": 0,
			}
		)
		settings.save()
		frappe.db.set_value(
			"Website Item",
			website_item_of(ITEM),
			{"published": 1, "allow_preorder": 1, "preorder_available_on": EXPECTED},
		)
		frappe.local.shopping_cart_settings = None

	def tearDown(self) -> None:
		frappe.db.rollback()
		frappe.local.shopping_cart_settings = None
		frappe.clear_document_cache("Webshop Settings", "Webshop Settings")

	def test_the_patch_adds_the_fields(self) -> None:
		for doctype, fieldname in (
			("Website Item", "allow_preorder"),
			("Website Item", "preorder_available_on"),
			*((doctype, "is_preorder") for doctype in LINE_DOCTYPES),
		):
			self.assertTrue(
				frappe.db.exists("Custom Field", {"dt": doctype, "fieldname": fieldname}), doctype
			)

	def test_out_of_stock_it_sells_as_a_pre_order(self) -> None:
		with patch.object(preorder, "get_web_item_qty_in_stock", return_value=stock(0)):
			self.assertTrue(is_preorder(ITEM))
			self.assertEqual(mark_preorder({}, ITEM), {"preorder": True, "preorder_available_on": EXPECTED})
		with patch.object(preorder, "get_web_item_qty_in_stock", return_value=stock(1)):
			self.assertFalse(is_preorder(ITEM))
			self.assertEqual(mark_preorder({}, ITEM), {"preorder": False, "preorder_available_on": None})
		with patch.object(preorder, "get_web_item_qty_in_stock", return_value=stock(0, is_stock_item=0)):
			self.assertFalse(is_preorder(ITEM))

	def test_only_items_that_allow_it(self) -> None:
		frappe.db.set_value("Website Item", {"item_code": ITEM}, "allow_preorder", 0)
		self.assertFalse(is_preorder(ITEM))
		self.assertFalse(is_preorder(None))

	def test_a_variant_follows_its_template(self) -> None:
		with patch.object(preorder.frappe, "get_cached_value", return_value=ITEM):
			terms = preorder_terms("_Test Preorder Variant")
			self.assertEqual(terms.get("allow_preorder") if terms else None, 1)
		with patch.object(preorder.frappe, "get_cached_value", return_value=None):
			self.assertIsNone(preorder_terms("_Test Preorder Variant"))

	def test_the_product_page_and_cards_are_told(self) -> None:
		with patch.object(preorder, "get_web_item_qty_in_stock", return_value=stock(0)):
			info: Any = get_product_info_for_website(ITEM, skip_quotation_creation=True)
			card = frappe._dict(item_code=ITEM, route="test-item")
			ProductQuery().add_display_details([card], [], [])
		self.assertTrue(info.product_info["preorder"])
		self.assertTrue(card.preorder)

	def test_cart_lines_are_flagged(self) -> None:
		line = {"item_code": ITEM, "qty": 1}
		cart = {"doctype": "Quotation", "order_type": "Shopping Cart", "items": [line]}
		doc = cast("Quotation", frappe.get_doc(cart))
		with patch.object(preorder, "get_web_item_qty_in_stock", return_value=stock(0)):
			flag_preorder_lines(doc)
		line = doc.items[0]
		self.assertEqual(line.get("is_preorder"), 1)
		self.assertEqual(getdate(cast("str", line.get("preorder_available_on"))), EXPECTED)
		with patch.object(preorder, "get_web_item_qty_in_stock", return_value=stock(1)):
			flag_preorder_lines(doc)
		self.assertEqual((line.get("is_preorder"), line.get("preorder_available_on")), (0, None))
		doc.order_type = "Sales"
		line.set("is_preorder", 1)
		flag_preorder_lines(doc)
		self.assertEqual(line.get("is_preorder"), 1)

	def test_checkout_skips_the_stock_check_for_a_pre_order_line_only(self) -> None:
		quotation = frappe.get_doc(
			{"doctype": "Quotation", "shipping_address_name": "_T-Address", "quotation_to": "Customer"}
		)
		order = frappe.get_doc(
			{
				"doctype": "Sales Order",
				"items": [
					{"item_code": ITEM, "qty": 5, "is_preorder": 1},
					{"item_code": ITEM, "qty": 5, "is_preorder": 0},
				],
			}
		)
		settings = frappe.get_doc(
			{"doctype": "Webshop Settings", "company": "_Test Company", "allow_items_not_in_stock": 0}
		)
		with (
			patch.object(quotation, "submit"),
			patch.object(cart, "_get_cart_quotation", return_value=quotation),
			patch.object(cart, "get_shopping_cart_settings", return_value=settings),
			patch.object(cart, "_make_sales_order", return_value={}),
			patch.object(cart.frappe, "get_doc", return_value=order),
			patch.object(cart, "get_web_item_qty_in_stock", return_value=stock(0)) as checked,
			self.assertRaisesRegex(frappe.ValidationError, "Not in Stock"),
		):
			cart.place_order()
		checked.assert_called_once()

	def test_the_hook_is_registered(self) -> None:
		self.assertIn(
			"webshop.webshop.preorders.preorder.flag_preorder_lines",
			cast("dict[str, dict[str, list[str]]]", frappe.get_hooks("doc_events"))["Quotation"]["validate"],
		)
