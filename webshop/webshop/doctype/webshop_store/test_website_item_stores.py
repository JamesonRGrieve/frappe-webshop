# SPDX-License-Identifier: AGPL-3.0-or-later
"""A Website Item sold in several stores (fork): beside its Webshop Store it may list further stores
(``additional_stores``). Every store-scoped path honours them: the store's item set, the product listing
query, SQL search, the product page and cart validation; an item in none of a store's lists stays out.

The request → store resolver belongs to another app (frappe-public-site-router), so these tests substitute
only that seam, patching each module that binds ``get_current_store`` by name."""

from typing import TYPE_CHECKING, cast
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

# Imported before any patch, as in test_coupon_code_store: Frappe imports doc_event modules lazily and this one
# binds get_current_store by name, so a first import inside a patch would keep the mock for good.
from webshop.tests.typed_helpers import item_page_context, listed_items, product_data
from webshop.webshop.crud_events.quotation import validate_shopping_cart_items
from webshop.webshop.doctype.webshop_store.test_coupon_code_store import website_item_of
from webshop.webshop.doctype.webshop_store.test_webshop_store import make_store
from webshop.webshop.shopping_cart.cart import update_cart
from webshop.webshop.store import sells_in_store, store_website_items

if TYPE_CHECKING:
	from unittest.mock import AsyncMock, MagicMock, _patch

	from frappe.core.doctype.user.user import User
	from frappe.model.document import Document

test_dependencies: list[str] = ["Price List", "Customer Group", "Currency Exchange", "Item"]

HUB = "_Test Multi Store Hub"
OUTLET = "_Test Multi Store Outlet"
OTHER = "_Test Multi Store Other"
ITEM = "_Test Item"
CART_USER = "test_multi_store_cart@example.com"
RESOLVERS = (
	"webshop.webshop.store.get_current_store",
	f"{validate_shopping_cart_items.__name__}.get_current_store",
	"webshop.templates.pages.product_search.get_current_store",
	"webshop.webshop.doctype.website_item.website_item.get_current_store",
)


class on_store:
	"""Every store resolver answers ``store``, as on that store's host."""

	def __init__(self, store: str) -> None:
		self.patches: list[_patch[MagicMock | AsyncMock]] = [
			patch(name, return_value=store) for name in RESOLVERS
		]

	def __enter__(self) -> None:
		for p in self.patches:
			p.start()
		frappe.local.shopping_cart_settings = None

	def __exit__(self, *_exc: object) -> None:
		for p in self.patches:
			p.stop()
		frappe.local.shopping_cart_settings = None


class TestWebsiteItemStores(FrappeTestCase):
	web_item: "Document"
	web_item_name: str

	def setUp(self) -> None:
		frappe.set_user("Administrator")
		settings = frappe.get_doc("Webshop Settings")
		settings.update(
			{
				"enabled": 1,
				"company": "_Test Company",
				"default_customer_group": "_Test Customer Group",
				"quotation_series": "_T-Quotation-",
				"price_list": "_Test Price List India",
			}
		)
		settings.save()
		for store in (HUB, OUTLET, OTHER):
			make_store(store, "_Test Company", "_Test Price List India", enable_checkout=0, show_price=1)
		if not frappe.db.get_value("Item Price", {"price_list": "_Test Price List India", "item_code": ITEM}):
			frappe.get_doc(
				{
					"doctype": "Item Price",
					"price_list": "_Test Price List India",
					"item_code": ITEM,
					"price_list_rate": 10,
				}
			).insert()
		self.web_item = frappe.get_doc("Website Item", website_item_of(ITEM))
		self.web_item.update(
			{"published": 1, "webshop_store": HUB, "additional_stores": [{"webshop_store": OUTLET}]}
		)
		self.web_item.save()
		self.web_item_name = str(self.web_item.name)

	def tearDown(self) -> None:
		frappe.set_user("Administrator")
		frappe.db.rollback()
		frappe.local.shopping_cart_settings = None
		frappe.clear_document_cache("Webshop Settings", "Webshop Settings")

	def test_a_store_sells_its_own_items_and_those_listing_it(self) -> None:
		self.assertIn(self.web_item_name, store_website_items(HUB))
		self.assertIn(self.web_item_name, store_website_items(OUTLET))
		self.assertNotIn(self.web_item_name, store_website_items(OTHER))
		for store, expected in ((HUB, True), (OUTLET, True), (OTHER, False)):
			with self.subTest(store=store):
				self.assertEqual(sells_in_store(self.web_item_name, store), expected)
				self.assertEqual(sells_in_store(self.web_item, store), expected)

	def test_the_listing_query_shows_it_in_each_of_its_stores_only(self) -> None:
		def listed(store: str) -> list[str]:
			with on_store(store):
				return [str(row.get("item_code")) for row in listed_items()["items"]]

		self.assertIn(ITEM, listed(HUB))
		self.assertIn(ITEM, listed(OUTLET))
		self.assertNotIn(ITEM, listed(OTHER))

	def test_sql_search_finds_it_in_each_of_its_stores_only(self) -> None:
		item_name = frappe.db.get_value("Website Item", self.web_item_name, "item_name")

		def found(store: str) -> list[str]:
			with on_store(store):
				rows = product_data(cast("str | None", item_name), 100)
				return [str(row.item_code) for row in rows]

		self.assertIn(ITEM, found(OUTLET))
		self.assertNotIn(ITEM, found(OTHER))

	def test_another_store_does_not_serve_its_page(self) -> None:
		page_context: frappe._dict[str, object] = frappe._dict()
		with on_store(OTHER), self.assertRaises(frappe.PageDoesNotExistError):
			item_page_context(self.web_item, page_context)

	def test_a_further_store_s_cart_takes_it_and_an_unrelated_store_s_refuses_it(self) -> None:
		if not frappe.db.exists("User", CART_USER):
			made = frappe.get_doc(
				{
					"doctype": "User",
					"user_type": "Website User",
					"email": CART_USER,
					"send_welcome_email": 0,
					"first_name": "Multi Store Cart",
				}
			).insert(ignore_permissions=True)
			user: User = cast("User", made)
			user.add_roles("Customer")
		frappe.set_user(CART_USER)
		with on_store(OUTLET):
			update_cart(ITEM, 1)
		with on_store(OTHER), self.assertRaisesRegex(frappe.ValidationError, "not sold in this store"):
			update_cart(ITEM, 1)
