# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (cart item checks, FDM 2026-12-15): another app refuses an item in the cart without the webshop
knowing the app, e.g. frappe-compliance's age-restricted items.

An app registers ``webshop_cart_item_checks`` in its hooks: dotted paths, each ``fn(item_code, **kwargs) ->
str | None``, returning the reason the item can't be bought online, or None to allow it. The kwargs are
``cart`` (the cart Quotation) and ``customer`` (its Customer, or None for a Lead's cart); a check takes
``**kwargs`` so more can be added. ``refuse_items`` runs on a cart Quotation's ``validate``, so it covers both
adding to the cart (``update_cart`` saves the cart) and checkout (``place_order`` submits it). Every check
runs for every line, in line then hook order; the first message refuses with the item's row, and the cart
shows it as its error. Desk quotations aren't checked."""

from typing import TYPE_CHECKING, Protocol, cast

import frappe
from frappe import _

if TYPE_CHECKING:
	from erpnext.selling.doctype.quotation.quotation import Quotation

HOOK = "webshop_cart_item_checks"


class CartItemCheck(Protocol):
	def __call__(self, item_code: str, /, **kwargs: object) -> str | None: ...


def checks() -> list[CartItemCheck]:
	"""Every registered check, in hook order."""
	return [cast("CartItemCheck", frappe.get_attr(path)) for path in frappe.get_hooks(HOOK)]


def customer_of(cart: "Quotation") -> str | None:
	"""The cart's Customer, or None for a Lead's cart."""
	return cart.party_name if cart.quotation_to == "Customer" and cart.party_name else None


def refusal(cart: "Quotation") -> str | None:
	"""The first registered check's message for a line of ``cart``, naming the row, or None."""
	registered = checks()
	customer = customer_of(cart)
	for line in cart.items:
		for check in registered:
			message = check(cast("str", line.item_code), cart=cart, customer=customer)
			if message:
				return _("Row #{0}: {1}").format(line.idx, message)
	return None


def refuse_items(doc: "Quotation", _method: str | None = None) -> None:
	"""Quotation ``validate``: a cart holding an item some app refuses isn't saved or ordered."""
	if doc.order_type != "Shopping Cart":
		return
	message = refusal(doc)
	if message:
		frappe.throw(message, title=_("Not Sold Online"))
