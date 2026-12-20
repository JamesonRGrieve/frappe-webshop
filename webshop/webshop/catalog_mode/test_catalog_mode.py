# SPDX-License-Identifier: AGPL-3.0-or-later
"""Catalog mode (fork, issue #8) against a real test site: a catalog-only Website Item is marked for the product
page and the listing's cards, a variant follows its template, and the cart refuses it."""

from typing import TYPE_CHECKING, Any, cast
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from webshop.patches.add_catalog_mode import execute as run_catalog_mode_patch
from webshop.webshop.catalog_mode import catalog
from webshop.webshop.catalog_mode.catalog import is_catalog_only, mark_catalog_only, refuse_catalog_items
from webshop.webshop.doctype.webshop_store.test_coupon_code_store import website_item_of
from webshop.webshop.product_data_engine.query import ProductQuery
from webshop.webshop.shopping_cart.product_info import get_product_info_for_website

if TYPE_CHECKING:
	from frappe.model.document import Document

test_dependencies: list[str] = ["Item", "Price List", "Customer Group"]

ITEM = "_Test Item"


def cart_quotation(item_code: str, order_type: str = "Shopping Cart") -> "Document":
	"""A cart Quotation as its ``validate`` hook sees it."""
	return frappe.get_doc(
		{"doctype": "Quotation", "order_type": order_type, "items": [{"idx": 1, "item_code": item_code}]}
	)


def doc_events() -> dict[str, dict[str, list[str]]]:
	return cast("dict[str, dict[str, list[str]]]", frappe.get_hooks("doc_events"))


class TestCatalogMode(FrappeTestCase):
	def setUp(self) -> None:
		frappe.set_user("Administrator")
		run_catalog_mode_patch()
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
		frappe.db.set_value("Website Item", website_item_of(ITEM), {"published": 1, "catalog_only": 1})
		frappe.local.shopping_cart_settings = None

	def tearDown(self) -> None:
		frappe.db.rollback()
		frappe.local.shopping_cart_settings = None
		frappe.clear_document_cache("Webshop Settings", "Webshop Settings")

	def test_the_patch_adds_the_field(self) -> None:
		self.assertTrue(frappe.db.exists("Custom Field", {"dt": "Website Item", "fieldname": "catalog_only"}))

	def test_a_catalog_only_item_is_marked(self) -> None:
		self.assertTrue(is_catalog_only(ITEM))
		self.assertEqual(mark_catalog_only({}, ITEM), {"catalog_only": True})
		frappe.db.set_value("Website Item", {"item_code": ITEM}, "catalog_only", 0)
		self.assertFalse(is_catalog_only(ITEM))
		self.assertFalse(is_catalog_only(None))

	def test_a_variant_without_its_own_website_item_follows_its_template(self) -> None:
		with patch.object(catalog.frappe, "get_cached_value", return_value=ITEM):
			self.assertTrue(is_catalog_only("_Test Catalog Variant"))
		with patch.object(catalog.frappe, "get_cached_value", return_value=None):
			self.assertFalse(is_catalog_only("_Test Catalog Variant"))

	def test_the_product_page_and_cards_are_told(self) -> None:
		info: Any = get_product_info_for_website(ITEM, skip_quotation_creation=True)
		self.assertTrue(info.product_info["catalog_only"])
		card = frappe._dict(item_code=ITEM, route="test-item")
		ProductQuery().add_display_details([card], [], [])
		self.assertTrue(card.catalog_only)

	def test_the_cart_refuses_it(self) -> None:
		with self.assertRaisesRegex(frappe.ValidationError, "can't be ordered online"):
			refuse_catalog_items(cart_quotation(ITEM))
		refuse_catalog_items(cart_quotation(ITEM, order_type="Sales"))
		frappe.db.set_value("Website Item", {"item_code": ITEM}, "catalog_only", 0)
		refuse_catalog_items(cart_quotation(ITEM))

	def test_the_hook_is_registered(self) -> None:
		self.assertIn(
			"webshop.webshop.catalog_mode.catalog.refuse_catalog_items",
			doc_events()["Quotation"]["validate"],
		)
