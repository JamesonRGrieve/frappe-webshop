# SPDX-License-Identifier: AGPL-3.0-or-later
"""Webshop Store (fork) against a real test site: the settings overlay, store lookup from the
order a document belongs to (several stores may share a company), the store carried from cart
Quotation to Sales Order, and unchanged upstream behaviour when no store resolver applies.
Host → store resolution is exercised end-to-end by frappe-public-site-router's tests,
the app that implements the webshop_store_resolver hook."""

from collections.abc import Callable
from typing import TYPE_CHECKING, Any, cast
from unittest.mock import patch

from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

import frappe
from erpnext.selling.doctype.quotation.quotation import make_sales_order
from frappe.tests.utils import FrappeTestCase
from webshop.patches.add_webshop_store_to_orders import execute as run_order_store_patch
from webshop.tests import schema
from webshop.webshop.doctype.webshop_settings.webshop_settings import get_shopping_cart_settings
from webshop.webshop.store import (
	apply_store_terms,
	get_current_store,
	get_document_store_settings,
	get_request_store_any,
	is_multi_store,
	overlay_store,
	public_route,
	public_routes,
)

if TYPE_CHECKING:
	from erpnext.selling.doctype.quotation.quotation import Quotation
	from webshop.webshop.doctype.webshop_store.webshop_store import WebshopStore

test_dependencies: list[str] = ["Price List", "Customer Group", "Currency Exchange"]


class TestWebshopStoreSchema(schema.SchemaCase):
	DOCTYPE = "Webshop Store"


HUB = "_Test 3S Hub Store"


def make_store(name: str, company: str, price_list: str, **extra: object) -> "WebshopStore":
	if frappe.db.exists("Webshop Store", name):
		frappe.delete_doc("Webshop Store", name, force=True)
	store = frappe.get_doc(
		{
			"doctype": "Webshop Store",
			"store_name": name,
			"enabled": 1,
			"company": company,
			"price_list": price_list,
			"default_customer_group": "_Test Customer Group",
			"quotation_series": "_T-Quotation-",
			**extra,
		}
	)
	return cast("WebshopStore", store.insert())


def make_store_quotation(store: str) -> "Quotation":
	from erpnext.selling.doctype.quotation.test_quotation import make_quotation

	quotation: Quotation = make_quotation(company="_Test Company", do_not_submit=True)
	quotation.set("webshop_store", store)
	if quotation.is_new():
		quotation.insert(ignore_permissions=True)
	else:
		quotation.save()
	return quotation


def on_shop_host() -> None:
	frappe.local.request = Request(EnvironBuilder(base_url="http://shop.test/").get_environ())


def drop_prefix(route: str) -> str:
	return route.removeprefix("zx/")


class TestWebshopStore(FrappeTestCase):
	store: "WebshopStore"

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
		self.store = make_store(HUB, "_Test Company 1", "_Test Price List", enable_checkout=0, show_price=1)

	def tearDown(self) -> None:
		frappe.db.rollback()
		frappe.clear_document_cache("Webshop Settings", "Webshop Settings")

	def test_overlay_applies_store_business_fields(self) -> None:
		overlaid = overlay_store(frappe.get_single("Webshop Settings"), self.store)
		self.assertEqual(overlaid.company, "_Test Company 1")
		self.assertEqual(overlaid.price_list, "_Test Price List")
		self.assertEqual(overlaid.show_price, 1)
		self.assertEqual(overlaid.webshop_store, HUB)
		# global behaviour still comes from Webshop Settings
		self.assertEqual(overlaid.enabled, 1)

	def test_overlay_does_not_leak_into_cached_settings(self) -> None:
		overlay_store(frappe.get_cached_doc("Webshop Settings"), self.store)
		self.assertEqual(frappe.get_cached_doc("Webshop Settings").get("company"), "_Test Company")

	def test_document_store_settings(self) -> None:
		base = frappe.get_doc("Webshop Settings")
		quotation = make_store_quotation(HUB)
		self.assertEqual(get_document_store_settings(base, "Quotation", quotation.name).webshop_store, HUB)
		self.assertIs(get_document_store_settings(base, "Sales Invoice", quotation.name), base)
		quotation.db_set("webshop_store", None)
		self.assertIs(get_document_store_settings(base, "Quotation", quotation.name), base)

	def test_disabled_store_is_not_used_for_documents(self) -> None:
		quotation = make_store_quotation(HUB)
		frappe.db.set_value("Webshop Store", HUB, "enabled", 0)
		base = frappe.get_doc("Webshop Settings")
		self.assertIs(get_document_store_settings(base, "Quotation", quotation.name), base)

	def test_store_is_carried_to_sales_order(self) -> None:
		quotation = make_store_quotation(HUB)
		quotation.submit()
		self.assertEqual(make_sales_order(str(quotation.name)).get("webshop_store"), HUB)

	def test_no_request_means_upstream_settings(self) -> None:
		frappe.local.request = None
		self.assertIsNone(get_current_store())
		settings = get_shopping_cart_settings()
		self.assertEqual(settings.company, "_Test Company")
		self.assertFalse(settings.get("webshop_store"))

	def test_public_route_unchanged_without_a_request(self) -> None:
		frappe.local.request = None
		self.assertEqual(public_route("zx/etsy-mug"), "zx/etsy-mug")
		self.assertEqual(public_route("/zx/etsy-mug"), "/zx/etsy-mug")
		self.assertIsNone(public_route(None))
		self.assertEqual(
			public_routes([{"route": "zx/a"}, {"route": None}]), [{"route": "zx/a"}, {"route": None}]
		)

	def test_public_route_applies_each_resolver_and_keeps_a_leading_slash(self) -> None:
		on_shop_host()
		try:
			with (
				patch("frappe.get_hooks", return_value=["resolver"]),
				patch("frappe.get_attr", return_value=drop_prefix),
			):
				self.assertEqual(public_route("zx/etsy-mug"), "etsy-mug")
				self.assertEqual(public_route("/zx/etsy-mug"), "/etsy-mug")
				self.assertEqual(public_routes([{"route": "zx/a"}]), [{"route": "a"}])
		finally:
			frappe.local.request = None

	def test_request_store_lookups(self) -> None:
		get_hooks, get_attr = frappe.get_hooks, frappe.get_attr

		def resolving_to(store: str | None):
			# Only the resolver hook is faked: Frappe's own queries read other hooks (filters_config) meanwhile.
			def hooks(hook: str | None = None, *args: Any, **kwargs: Any) -> object:
				return ["resolver"] if hook == "webshop_store_resolver" else get_hooks(hook, *args, **kwargs)

			def attr(path: str) -> Callable[[], object]:
				return (lambda: store) if path == "resolver" else get_attr(path)

			return patch("frappe.get_hooks", side_effect=hooks), patch("frappe.get_attr", side_effect=attr)

		on_shop_host()
		try:
			hooks, attr = resolving_to(HUB)
			with hooks, attr:
				self.assertEqual((get_current_store(), get_request_store_any()), (HUB, HUB))
			self.store.db_set("enabled", 0)
			hooks, attr = resolving_to(HUB)
			with hooks, attr:
				# A disabled store serves nothing, but its host still finds it (a not-yet-launched store's intro).
				self.assertEqual((get_current_store(), get_request_store_any()), (None, HUB))
			hooks, attr = resolving_to(None)
			with hooks, attr:
				self.assertEqual((get_current_store(), get_request_store_any()), (None, None))
		finally:
			frappe.local.request = None
		self.assertIsNone(get_request_store_any())

	def test_is_multi_store(self) -> None:
		self.assertTrue(is_multi_store())
		frappe.db.set_value("Webshop Store", HUB, "enabled", 0)
		self.assertFalse(is_multi_store())

	def test_several_stores_per_company(self) -> None:
		# e.g. Stifle Manufacturing and Stifle Apiary both sell as one company
		second = make_store("_Test Second Hub Store", "_Test Company 1", "_Test Price List")
		self.assertEqual(second.company, self.store.company)
		base = frappe.get_doc("Webshop Settings")
		quotation = make_store_quotation(str(second.name))
		self.assertEqual(
			get_document_store_settings(base, "Quotation", quotation.name).webshop_store, second.name
		)

	def test_store_order_terms_reach_the_sales_order(self) -> None:
		self.store.db_set("order_terms", "<p>Ship it USPS.</p>")
		store = cast("WebshopStore", frappe.get_doc("Webshop Store", HUB))
		settings = overlay_store(frappe.get_doc("Webshop Settings"), store)
		self.assertEqual(settings.order_terms, "<p>Ship it USPS.</p>")

		quotation = make_store_quotation(HUB)
		apply_store_terms(quotation, settings)
		self.assertEqual(quotation.terms, "<p>Ship it USPS.</p>")
		quotation.save()
		quotation.submit()
		self.assertEqual(make_sales_order(str(quotation.name)).terms, "<p>Ship it USPS.</p>")

	def test_store_order_terms_never_replace_chosen_terms(self) -> None:
		self.store.db_set("order_terms", "<p>Store.</p>")
		store = cast("WebshopStore", frappe.get_doc("Webshop Store", HUB))
		settings = overlay_store(frappe.get_doc("Webshop Settings"), store)
		quotation = make_store_quotation(HUB)
		quotation.terms = "<p>Chosen.</p>"
		apply_store_terms(quotation, settings)
		self.assertEqual(quotation.terms, "<p>Chosen.</p>")

	def test_no_store_terms_leaves_the_quotation_alone(self) -> None:
		quotation = make_store_quotation(HUB)
		apply_store_terms(quotation, frappe.get_doc("Webshop Settings"))
		self.assertFalse(quotation.get("terms"))

	# migration
	def test_order_store_patch_is_idempotent(self) -> None:
		run_order_store_patch()
		run_order_store_patch()
		for doctype in ("Quotation", "Sales Order"):
			field = frappe.get_meta(doctype).get_field("webshop_store")
			assert field is not None
			self.assertEqual((field.fieldtype, field.options, field.read_only), ("Link", "Webshop Store", 1))
			self.assertEqual(
				frappe.db.count("Custom Field", {"dt": doctype, "fieldname": "webshop_store"}), 1
			)
