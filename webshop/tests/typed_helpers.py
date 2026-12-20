# SPDX-License-Identifier: AGPL-3.0-or-later
"""Typed calls into upstream's untyped functions that the fork's tests make. Each helper casts the function it
names to its real signature and calls it, looking the function up on its module or object at call time, so a test
that patches it is still honoured. They exist for the type checker only: nothing here changes what is called."""

from collections.abc import Callable
from contextlib import ContextDecorator
from types import ModuleType
from typing import TYPE_CHECKING, TypedDict, cast

import frappe
from frappe.tests import utils as frappe_test_utils
from webshop.templates.pages import product_search, wishlist
from webshop.webshop.crud_events.price_list import check_impact_on_cart
from webshop.webshop.doctype.override_doctype.payment_request import PaymentRequest
from webshop.webshop.doctype.website_item import website_item
from webshop.webshop.product_data_engine.query import ProductQuery
from webshop.webshop.shopping_cart import cart, product_info

if TYPE_CHECKING:
	from erpnext.accounts.doctype.subscription.subscription import Subscription
	from erpnext.selling.doctype.quotation.quotation import Quotation
	from frappe.model.document import Document
	from webshop.webshop.doctype.override_doctype.item_group import WebshopItemGroup
	from webshop.webshop.doctype.website_item.website_item import MetatagsContext, WebsiteItem


class Results(TypedDict):
	"""What the search endpoints answer: the rows found, each a dict of its fields."""

	results: list[dict[str, object]]


class ProductInfoOfItem(TypedDict):
	"""What ``get_product_info_for_website`` answers: the item's price, stock and flags, and the cart settings."""

	product_info: dict[str, object]


class ListedItems(TypedDict):
	"""What ``ProductQuery.query`` answers: the listing's rows (each a Frappe dict) and how many there are."""

	items: list[frappe._dict[str, object]]
	items_count: int


change_settings: Callable[..., ContextDecorator] = cast(
	"Callable[..., ContextDecorator]", frappe_test_utils.change_settings
)


def page_context(page: ModuleType, context: object) -> None:
	"""``page.get_context(context)``: a www or template page's context builder."""
	cast("Callable[[object], None]", page.get_context)(context)


def price_list_impact(doc: object) -> None:
	"""The Price List hook that re-validates what a currency change affects."""
	cast("Callable[[object], None]", check_impact_on_cart.execute)(doc)


def payment_authorized(request: "Document", status: str) -> str | None:
	return cast("Callable[[str], str | None]", cast("PaymentRequest", request).on_payment_authorized)(status)


def gateway_details(args: object) -> object:
	return cast("Callable[[object], object]", PaymentRequest.get_gateway_details)(args)


def item_page_context(item: "Document", context: object) -> None:
	"""The Website Item's page context builder."""
	page: WebsiteItem = cast("WebsiteItem", item)
	cast("Callable[[object], None]", page.get_context)(context)


def category_page_context(group: "Document", context: object) -> None:
	"""The Item Group's page context builder, which the fork's override adds."""
	page: WebshopItemGroup = cast("WebshopItemGroup", group)
	cast("Callable[[object], None]", page.get_context)(context)


def item_metatags(item: "Document", context: "MetatagsContext") -> None:
	"""The Website Item's metatags, written onto ``context``."""
	cast("WebsiteItem", item).set_metatags(context)


def new_website_item(item: "Document") -> list[str]:
	"""Publish ``item`` as a Website Item: its name and its title."""
	return cast("Callable[[Document], list[str]]", website_item.make_website_item)(item)


def apply_coupon_code(code: str, referral_sales_partner: str | None) -> "Quotation":
	"""The cart's quotation with ``code`` applied."""
	return cast("Callable[[str, str | None], Quotation]", cart.apply_coupon_code)(
		code, referral_sales_partner
	)


def product_info_of(item_code: str) -> ProductInfoOfItem:
	"""``get_product_info_for_website`` without a cart quotation."""
	found = cast("Callable[..., ProductInfoOfItem]", product_info.get_product_info_for_website)
	return found(item_code, skip_quotation_creation=True)


def add_display_details(card: frappe._dict[str, str]) -> None:
	"""Add the price, stock and flags of the item ``card`` stands for."""
	cast(
		"Callable[[list[frappe._dict[str, str]], list[object], list[str]], object]",
		ProductQuery().add_display_details,
	)([card], [], [])


def listed_items() -> ListedItems:
	"""The product listing as a store's host serves it: no attribute or field filters."""
	return cast("Callable[..., ListedItems]", ProductQuery().query)(attributes={}, fields={})


def product_data(search: str | None, limit: int) -> list[frappe._dict[str, object]]:
	"""The SQL search of the listing page."""
	found = cast("Callable[..., list[frappe._dict[str, object]]]", product_search.get_product_data)
	return found(search=search, limit=limit)


def search_products(query: str) -> Results:
	"""The (Redisearch or SQL) product search."""
	return cast("Callable[[str], Results]", product_search.product_search)(query)


def category_suggestions(query: str) -> Results:
	"""The category autocomplete."""
	return cast("Callable[[str], Results]", product_search.get_category_suggestions)(query)


def wishlist_items() -> list[object]:
	"""The signed-in user's wishlist rows."""
	return cast("Callable[[], list[object]]", wishlist.get_wishlist_items)()


def category_records(page: ModuleType, categories: list[str]) -> dict[str, list[object]]:
	"""The shop-by-category page's rows per category."""
	return cast("Callable[[list[str]], dict[str, list[object]]]", page.get_category_records)(categories)


def process_subscription(subscription: "Subscription", posting_date: object) -> object:
	"""Run a Subscription's renewal as of ``posting_date``."""
	return cast("Callable[[object], object]", subscription.process)(posting_date)


def apply_shipping_rule(shipping_rule: str) -> object:
	"""Put ``shipping_rule`` on the cart's quotation."""
	return cast("Callable[[str], object]", cart.apply_shipping_rule)(shipping_rule)
