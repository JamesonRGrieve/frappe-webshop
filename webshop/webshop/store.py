# SPDX-License-Identifier: AGPL-3.0-or-later
"""Multi-store resolution (fork addition).

A site can host several storefronts (``Webshop Store``); a company may sell through several of
them (e.g. one per business line). Which store serves a request is decided by whichever app maps
the site's public hosts to businesses: it registers a ``webshop_store_resolver`` hook (a callable
returning the store name for the current request, or None). The store's business fields are then
overlaid on a copy of Webshop Settings, so every upstream code path that reads cart settings keeps
working unchanged and simply sees that store's values. With no resolver installed, or no store for
this request, nothing is overlaid and Webshop Settings applies exactly as upstream.

Cart quotations record their store (``webshop_store`` on Quotation, carried to the Sales Order),
so documents handled away from the store's host (order pages, payment callbacks) find their store
from the document, never from its company.

Coupon codes are unique per store (``webshop_store`` on Coupon Code; empty = every store), so
separate businesses can each run e.g. ``SAVE10``; a cart applies only its own store's codes.

``StoreSettings`` is Webshop Settings with a store's fields overlaid, for the type checker only."""

from collections.abc import MutableMapping
from typing import TYPE_CHECKING, Any, cast, overload

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

if TYPE_CHECKING:
	from erpnext.selling.doctype.quotation.quotation import Quotation
	from frappe.model.document import Document
	from frappe.types import DF
	from webshop.webshop.doctype.webshop_store.webshop_store import WebshopStore
	from webshop.webshop.doctype.website_item_store.website_item_store import WebsiteItemStore

	class StoreSettings(Document):
		"""Webshop Settings as a store sees them: its business fields overlaid (``STORE_FIELDS``). Stands in for
		``WebshopSettings``, of which it declares the one method the fork calls."""

		enabled: DF.Check
		company: DF.Link
		price_list: DF.Link
		default_customer_group: DF.Link
		quotation_series: DF.Data
		save_quotations_as_draft: DF.Check
		enable_checkout: DF.Check
		payment_success_url: DF.Data | None
		payment_gateway_account: DF.Link | None
		show_price: DF.Check
		hide_price_for_guest: DF.Check
		show_stock_availability: DF.Check
		allow_items_not_in_stock: DF.Check
		show_quantity_in_website: DF.Check
		show_contact_us_button: DF.Check
		order_terms: DF.TextEditor | None
		webshop_store: DF.Link | None

		def validate_price_list_exchange_rate(self) -> None: ...


ORDER_STORE_FIELD = {
	"fieldname": "webshop_store",
	"fieldtype": "Link",
	"options": "Webshop Store",
	"label": "Webshop Store",
	"insert_after": "order_type",
	"read_only": 1,
	"description": "The webshop storefront this order was placed through.",
}
ORDER_DOCTYPES = ("Quotation", "Sales Order")

COUPON_STORE_FIELD = {
	"fieldname": "webshop_store",
	"fieldtype": "Link",
	"options": "Webshop Store",
	"label": "Webshop Store",
	"insert_after": "coupon_code",
	"description": "The storefront this code can be applied in. Leave empty for every store.",
}
COUPON_TABLE = "tabCoupon Code"

STORE_FIELDS = (
	"company",
	"price_list",
	"default_customer_group",
	"quotation_series",
	"save_quotations_as_draft",
	"enable_checkout",
	"payment_success_url",
	"payment_gateway_account",
	"show_price",
	"hide_price_for_guest",
	"show_stock_availability",
	"allow_items_not_in_stock",
	"show_quantity_in_website",
	"show_contact_us_button",
	"order_terms",
)


def get_current_store() -> str | None:
	"""The enabled store serving this request, or None."""
	if not getattr(frappe.local, "request", None):
		return None
	for resolver in frappe.get_hooks("webshop_store_resolver"):
		store = frappe.get_attr(resolver)()
		if store and frappe.db.get_value("Webshop Store", store, "enabled"):
			return str(store)
	return None


def get_request_store_any() -> str | None:
	"""The store the request's host resolves to, enabled or not (e.g. to show a not-yet-launched store's listing intro),
	or None."""
	if not getattr(frappe.local, "request", None):
		return None
	for resolver in frappe.get_hooks("webshop_store_resolver"):
		store = frappe.get_attr(resolver)()
		if store and frappe.db.exists("Webshop Store", store):
			return str(store)
	return None


@overload
def public_route(route: str) -> str: ...


@overload
def public_route(route: str | None) -> str | None: ...


def public_route(route: str | None) -> str | None:
	"""The path a stored route is linked at on this request's host. Each ``webshop_route_resolver`` hook (a
	callable taking a route without its leading slash, registered by another app; JamesonRGrieve/frappe-public-site-
	router drops the host's own route prefix) maps it in turn. A leading slash is kept. No resolver, no request or no
	route → the route unchanged (exact upstream behaviour)."""
	if not route or not getattr(frappe.local, "request", None):
		return route
	path = route.lstrip("/")
	for resolver in frappe.get_hooks("webshop_route_resolver"):
		path = str(frappe.get_attr(resolver)(path))
	return f"/{path}" if route.startswith("/") else path


def public_routes[R: MutableMapping[str, Any]](rows: list[R]) -> list[R]:
	"""``rows`` (dicts carrying a ``route``) with each route as ``public_route`` links it; changed in place."""
	for row in rows:
		if row.get("route"):
			row["route"] = public_route(str(row["route"]))
	return rows


def store_website_items(store: str | None) -> list[str]:
	"""The Website Items ``store`` sells: those whose Webshop Store it is, and those that list it among
	their further stores (``additional_stores``, child Website Item Store)."""
	primary = frappe.get_all("Website Item", filters={"webshop_store": store}, pluck="name")
	further = frappe.get_all(
		"Website Item Store",
		filters={"webshop_store": store, "parenttype": "Website Item", "parentfield": "additional_stores"},
		pluck="parent",
	)
	return sorted(set(primary) | {str(parent) for parent in further})


def sells_in_store(web_item: "str | Document", store: str | None) -> bool:
	"""True when Website Item ``web_item`` (a name or a document) is sold in ``store``. A document is read
	as it stands in memory (a page being rendered); a name is read from the database, never a cache."""
	if not isinstance(web_item, str):
		further: list[WebsiteItemStore] = cast(
			"list[WebsiteItemStore]", web_item.get("additional_stores") or []
		)
		return web_item.get("webshop_store") == store or any(row.webshop_store == store for row in further)
	if frappe.db.get_value("Website Item", web_item, "webshop_store") == store:
		return True
	return bool(
		frappe.db.exists(
			"Website Item Store",
			{
				"parent": web_item,
				"parenttype": "Website Item",
				"parentfield": "additional_stores",
				"webshop_store": store,
			},
		)
	)


def is_multi_store() -> bool:
	"""True once any store exists — store-scoped pages then must not be served from a
	path-keyed HTML cache shared across hosts."""
	return bool(frappe.db.exists("Webshop Store", {"enabled": 1}))


def overlay_store(settings: "Document", store: "WebshopStore") -> "StoreSettings":
	"""A copy of ``settings`` (Webshop Settings) with ``store``'s business fields applied."""
	overlaid = cast("StoreSettings", frappe.copy_doc(settings, ignore_no_copy=True))
	overlaid.name = settings.name
	for field in STORE_FIELDS:
		overlaid.set(field, store.get(field))
	overlaid.webshop_store = store.name
	return overlaid


def apply_store_terms(doc: Quotation, settings: "Document") -> None:
	"""Put the store's order terms (``order_terms``, the store's own text) on a cart quotation that has
	none, so the cart, the quotation and the sales order made from it carry them. No store or no terms:
	unchanged."""
	terms = settings.get("order_terms")
	if terms and not doc.get("terms"):
		doc.terms = cast("str", terms)


def get_store_settings(settings: "Document") -> "StoreSettings":
	"""``settings`` as the current request's store sees them (unchanged when no store applies)."""
	store_name = get_current_store()
	if not store_name:
		return cast("StoreSettings", settings)
	store = cast("WebshopStore", frappe.get_cached_doc("Webshop Store", str(store_name)))
	return language_price_list(overlay_store(settings, store))


def language_price_list(settings: "StoreSettings") -> "StoreSettings":
	"""Languages (issue #12): the price list a ``webshop_price_list_resolver`` hook names for this request replaces
	the store's (frappe-public-site-router: the price list of the request's language on its Public Site, so a
	language can sell in its own currency). No hook or no answer: unchanged."""
	for resolver in frappe.get_hooks("webshop_price_list_resolver"):
		price_list = frappe.get_attr(resolver)()
		if price_list:
			settings.price_list = str(price_list)
	return settings


def get_document_store_settings(settings: "Document", doctype: str, name: str | None) -> "StoreSettings":
	"""``settings`` as the store that took order ``doctype``/``name`` (a cart Quotation or its Sales
	Order) sees them — for documents handled outside that store's host, e.g. a gateway callback.
	Unchanged when the order has no store or its store is disabled."""
	store_name = frappe.db.get_value(doctype, name, "webshop_store") if doctype in ORDER_DOCTYPES else None
	if not (store_name and frappe.db.get_value("Webshop Store", str(store_name), "enabled")):
		return cast("StoreSettings", settings)
	store = cast("WebshopStore", frappe.get_cached_doc("Webshop Store", str(store_name)))
	return overlay_store(settings, store)


def add_order_store_fields() -> None:
	"""The ``webshop_store`` link on Quotation and Sales Order (install + patch)."""
	create_custom_fields({doctype: [ORDER_STORE_FIELD] for doctype in ORDER_DOCTYPES})


def coupon_store_filters(store: str | None) -> list[list[str]]:
	"""``or_filters`` matching the Coupon Codes usable in ``store``: its own codes and codes with no
	store, which apply in every store. With no store, only codes with no store."""
	or_filters = [["webshop_store", "is", "not set"]]
	if store:
		or_filters.append(["webshop_store", "=", store])
	return or_filters


def scope_coupon_codes_to_stores() -> None:
	"""Make coupon codes unique per store instead of site-wide (install + patch; idempotent).

	Adds the ``webshop_store`` link on Coupon Code, overrides ERPNext's ``unique`` on
	``coupon_code`` and drops its database unique index. Uniqueness per store is then enforced by
	``crud_events.coupon_code.validate_store_unique``. ``coupon_name`` (the record name) stays unique."""
	create_custom_fields({"Coupon Code": [COUPON_STORE_FIELD]})
	frappe.make_property_setter(
		{
			"doctype": "Coupon Code",
			"doctype_or_field": "DocField",
			"fieldname": "coupon_code",
			"property": "unique",
			"value": 0,
			"property_type": "Check",
		}
	)
	while index := unique_code_index():
		frappe.db.sql_ddl(f"ALTER TABLE `{COUPON_TABLE}` DROP INDEX `{index}`")


def unique_code_index() -> str | None:
	"""The name of a unique database index led by Coupon Code's ``coupon_code`` (MariaDB), or None."""
	query = f"SHOW INDEX FROM `{COUPON_TABLE}` WHERE Column_name = 'coupon_code'"
	rows = frappe.db.sql(f"{query} AND Seq_in_index = 1 AND Non_unique = 0", as_dict=True)
	return str(rows[0]["Key_name"]) if rows else None
