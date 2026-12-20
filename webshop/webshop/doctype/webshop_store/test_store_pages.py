# SPDX-License-Identifier: AGPL-3.0-or-later
"""The multi-store edits inside upstream's pages and documents (fork), unit by unit: the order page and payment request
read their order's store, the product, item group, listing, category, wishlist and search pages scope to the request's
store and link at its paths, place_order carries the store onto the quotation, and a price list's currency change
re-validates its stores. Redisearch, the payment gateway and the page bodies past the fork's lines are mocked."""

import importlib
from collections.abc import Sequence
from types import ModuleType, SimpleNamespace
from typing import TYPE_CHECKING, cast
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests.utils import FrappeTestCase
from webshop.templates.pages import order, product_search, wishlist
from webshop.tests.typed_helpers import (
	category_page_context,
	category_records,
	category_suggestions,
	gateway_details,
	item_metatags,
	item_page_context,
	page_context,
	payment_authorized,
	price_list_impact,
	product_data,
	search_products,
	wishlist_items,
)
from webshop.webshop.crud_events.price_list import check_impact_on_cart
from webshop.webshop.doctype.override_doctype import item_group
from webshop.webshop.doctype.override_doctype.payment_request import PaymentRequest
from webshop.webshop.doctype.webshop_store.test_coupon_code_store import website_item_of
from webshop.webshop.doctype.webshop_store.test_webshop_store import make_store
from webshop.webshop.doctype.webshop_store.webshop_store import WebshopStore
from webshop.webshop.doctype.website_item import website_item
from webshop.webshop.shopping_cart import cart

if TYPE_CHECKING:
	from erpnext.selling.doctype.quotation.quotation import Quotation
	from frappe.model.document import Document
	from webshop.webshop.doctype.website_item.website_item import MetatagsContext

test_dependencies: list[str] = ["Price List", "Customer Group", "Currency Exchange", "Item", "Item Group"]

STORE = "_Test Store Pages"
ITEM = "_Test Item"
PRICE_LIST = "_Test Price List India"
all_products: ModuleType = importlib.import_module("webshop.www.all-products.index")
shop_by_category: ModuleType = importlib.import_module("webshop.www.shop-by-category.index")


class Stop(Exception):
	"""Ends a page past the fork's lines, so the rest of upstream's page body need not run."""


def attrs(**values: object) -> frappe._dict[str, object]:
	"""A Frappe dict (attribute access) of ``values``: a page's context, or a stand-in upstream's pages read."""
	return frappe._dict(values)


def same[T](rows: list[T]) -> list[T]:
	return rows


class TestStorePages(FrappeTestCase):
	store: WebshopStore

	def setUp(self) -> None:
		frappe.set_user("Administrator")
		self.store = make_store(
			STORE, "_Test Company", PRICE_LIST, enable_checkout=0, listing_intro="<p>Coming soon</p>"
		)

	def tearDown(self) -> None:
		frappe.set_user("Administrator")
		frappe.db.rollback()
		frappe.local.shopping_cart_settings = None

	def test_order_page_checkout_is_the_orders_store(self) -> None:
		from erpnext.selling.doctype.quotation.test_quotation import make_quotation

		quotation: Quotation = make_quotation(company="_Test Company", do_not_submit=True)
		if quotation.is_new():
			quotation.insert(ignore_permissions=True)
		frappe.form_dict.update({"doctype": "Quotation", "name": cast("str", quotation.name)})
		settings = attrs(enable_checkout=7)
		try:
			with (
				patch.object(order, "get_document_store_settings", return_value=settings) as store_settings,
				patch("frappe.has_website_permission", return_value=True),
			):
				context = attrs()
				page_context(order, context)
		finally:
			frappe.form_dict.pop("doctype", None)
			frappe.form_dict.pop("name", None)
		self.assertEqual(context.enabled_checkout, 7)
		self.assertEqual(store_settings.call_args.args[1:], ("Quotation", quotation.name))

	def test_payment_lands_where_the_orders_store_says(self) -> None:
		request = PaymentRequest(
			{"doctype": "Payment Request", "reference_doctype": "Sales Order", "reference_name": "_T-SO"}
		)
		with patch(
			"webshop.webshop.doctype.override_doctype.payment_request.get_document_store_settings",
			return_value=attrs(enabled=0),
		) as store_settings:
			self.assertIsNone(payment_authorized(request, "Completed"))
		self.assertEqual(store_settings.call_args.args[1:], ("Sales Order", "_T-SO"))

	def test_gateway_account_is_the_orders_stores(self) -> None:
		args = attrs(order_type="Shopping Cart", dt="Sales Order", dn="_T-SO")
		with (
			patch(
				"webshop.webshop.doctype.override_doctype.payment_request.get_document_store_settings",
				side_effect=Stop,
			) as store_settings,
			self.assertRaises(Stop),
		):
			gateway_details(args)
		self.assertEqual(store_settings.call_args.args[1:], ("Sales Order", "_T-SO"))

	def test_place_order_carries_the_store_and_its_terms(self) -> None:
		def submit() -> None:
			raise Stop

		quotation = attrs(terms=None, flags=attrs(), submit=submit)
		quotation.set = quotation.__setitem__
		settings = attrs(company="_Test Company", webshop_store=STORE, order_terms="Ship it in")
		with (
			patch.object(cart, "_get_cart_quotation", return_value=quotation),
			patch.object(cart, "get_shopping_cart_settings", return_value=settings),
			self.assertRaises(Stop),
		):
			cart.place_order()
		self.assertEqual(
			(quotation.company, quotation.webshop_store, quotation.terms),
			("_Test Company", STORE, "Ship it in"),
		)

	def test_price_list_currency_change_revalidates_its_stores(self) -> None:
		doc = attrs(name=PRICE_LIST, currency="_T-NEW")
		doc.is_new = lambda: False
		doc.get_doc_before_save = lambda: attrs(currency="_T-OLD")
		with (
			patch.object(check_impact_on_cart, "validate_cart_settings"),
			patch.object(WebshopStore, "validate") as validate,
		):
			price_list_impact(doc)
		validate.assert_called()

	def test_price_list_without_a_currency_change_leaves_its_stores(self) -> None:
		doc = attrs(name=PRICE_LIST, currency="INR")
		doc.is_new = lambda: False
		doc.get_doc_before_save = lambda: attrs(currency="INR")
		with patch.object(WebshopStore, "validate") as validate:
			price_list_impact(doc)
		validate.assert_not_called()

	def test_item_group_page_of_a_single_store_site_is_cached_and_translated(self) -> None:
		context = attrs()
		group = frappe.get_doc("Item Group", "_Test Item Group")
		with (
			patch.object(item_group, "is_multi_store", return_value=False),
			patch.object(item_group, "translate_category") as translate,
		):
			category_page_context(group, context)
		self.assertNotIn("no_cache", context)
		translate.assert_called_once_with(group, context)

	def test_item_group_page_is_not_cached_across_stores(self) -> None:
		context = attrs()
		group = frappe.get_doc("Item Group", "_Test Item Group")
		with (
			patch.object(item_group, "is_multi_store", return_value=True),
			patch.object(item_group, "ProductFiltersBuilder", side_effect=Stop),
			self.assertRaises(Stop),
		):
			category_page_context(group, context)
		self.assertEqual(context.no_cache, 1)

	def web_item(self) -> Document:
		return frappe.get_doc("Website Item", website_item_of(ITEM))

	def test_product_page_is_not_cached_across_stores(self) -> None:
		item = self.web_item()
		item.set("webshop_store", STORE)
		context = attrs()
		with (
			patch.object(website_item, "get_current_store", return_value=STORE),
			patch.object(website_item, "get_parent_item_groups", side_effect=Stop),
			self.assertRaises(Stop),
		):
			item_page_context(item, context)
		self.assertEqual(context.no_cache, 1)

	def test_product_page_of_a_single_store_site_may_be_cached(self) -> None:
		context = attrs()
		with (
			patch.object(website_item, "get_current_store", return_value=None),
			patch.object(website_item, "is_multi_store", return_value=False),
			patch.object(website_item, "get_parent_item_groups", side_effect=Stop),
			self.assertRaises(Stop),
		):
			item_page_context(self.web_item(), context)
		self.assertNotIn("no_cache", context)

	def test_product_page_metatags_link_at_the_hosts_path(self) -> None:
		item = self.web_item()
		item.set("description", "<p>A test item</p>")
		context = attrs(route="products/test-item", website_image=None)
		page: MetatagsContext = cast("MetatagsContext", context)
		with patch.object(website_item, "public_route", return_value="test-item") as route:
			item_metatags(item, page)
		route.assert_called_once_with("products/test-item")
		metatags = cast("frappe._dict[str, str]", context.metatags)
		self.assertTrue(cast("str", metatags.url).endswith("/test-item"))

	def test_listing_shows_the_stores_intro(self) -> None:
		context = attrs()
		with (
			patch.object(all_products, "ProductFiltersBuilder", MagicMock()),
			patch.object(all_products, "get_request_store_any", return_value=STORE),
		):
			page_context(all_products, context)
		self.assertEqual(context.listing_intro, "<p>Coming soon</p>")

	def test_category_tabs_link_at_the_hosts_paths(self) -> None:
		with patch.object(shop_by_category, "public_routes", side_effect=same) as routes:
			records = category_records(shop_by_category, ["item_group"])
		routes.assert_called_once()
		self.assertIsInstance(records["item_group"], list)

	def test_wishlist_links_at_the_hosts_paths(self) -> None:
		if not frappe.db.exists("Wishlist", "Administrator"):
			frappe.get_doc({"doctype": "Wishlist", "user": "Administrator"}).insert(ignore_permissions=True)
		with patch.object(wishlist, "public_routes", side_effect=same) as routes:
			self.assertIsInstance(wishlist_items(), list)
		routes.assert_called_once()

	def test_sql_search_with_no_store_searches_every_item(self) -> None:
		with patch.object(product_search, "get_current_store", return_value=None):
			self.assertIsInstance(product_data("_Test", 5), list)


def redis(docs: Sequence[object] = (), suggestions: Sequence[object] = ()) -> MagicMock:
	"""A Redisearch client whose index returns ``docs`` and whose autocomplete returns ``suggestions``."""
	index = MagicMock()
	index.sugget.return_value = list(suggestions)
	index.search.return_value = SimpleNamespace(docs=list(docs))
	client = MagicMock()
	client.ft.return_value = index
	return client


class TestStoreRedisearch(FrappeTestCase):
	def test_redisearch_results_keep_only_the_stores_items(self) -> None:
		docs = [
			SimpleNamespace(name="_T-IN", ranking=1, route="in"),
			SimpleNamespace(name="_T-OUT", ranking=2, route="out"),
		]
		for store, expected in ((STORE, ["_T-IN"]), (None, ["_T-OUT", "_T-IN"])):
			with (
				self.subTest(store=store),
				patch.object(product_search, "is_redisearch_enabled", return_value=True),
				patch("frappe.cache", return_value=redis(docs)),
				patch.object(product_search, "get_current_store", return_value=store),
				patch.object(product_search, "store_website_items", return_value=["_T-IN"]),
			):
				results = search_products("test item")["results"]
			self.assertEqual([row["name"] for row in results], expected)

	def test_category_suggestions_link_at_the_hosts_paths(self) -> None:
		payload = SimpleNamespace(payload='{"name": "_T-Group", "route": "t-group"}')
		with (
			patch.object(product_search, "is_redisearch_enabled", return_value=True),
			patch("frappe.cache", return_value=redis(suggestions=[payload])),
		):
			results = category_suggestions("t-gr")["results"]
		self.assertEqual(results, [{"name": "_T-Group", "route": "t-group"}])
		with patch.object(product_search, "is_redisearch_enabled", return_value=False):
			self.assertIsInstance(category_suggestions("_Test")["results"], list)
