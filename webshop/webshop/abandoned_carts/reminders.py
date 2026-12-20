# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (abandoned carts, issue #16): the reminder email and the link that restores the cart.

``send_reminders`` (hourly) reminds, once, each cart left untouched for the store's ``abandoned_cart_hours``, of a
store with reminders on, when the cart's address is on the store's marketing list (``consent.is_opted_in``). Carts
older than the link's validity on top of that are left alone, so turning reminders on doesn't mail every old cart.
The email's unsubscribe link (Frappe's signed ``frappe.email.queue.unsubscribe``, for the store's Email Group) takes
the address off the list; Frappe also skips an address that unsubscribed from it, or globally.

The email is the Email Template Webshop Settings names (the ``Webshop Abandoned Cart`` fixture by default), in the
cart's language (issue #12).

The restore link (``restore_cart``) carries the cart and an expiry signed with the site's key. Opened by the cart's
owner (a guest is sent to log in first), it makes that cart the one the shop shows and opens it."""

import hashlib
import hmac
from typing import TYPE_CHECKING, cast
from urllib.parse import quote

import frappe
from frappe import _
from frappe.utils.data import add_to_date, get_url, now_datetime
from frappe.utils.password import get_encryption_key
from webshop.webshop.abandoned_carts.consent import Marketing, is_opted_in, marketing_settings
from webshop.webshop.abandoned_carts.fields import REMINDED_ON
from webshop.webshop.emails.fields import ABANDONED_CART_FIELD, ABANDONED_CART_TEMPLATE
from webshop.webshop.emails.mail import render, store_name

if TYPE_CHECKING:
	from datetime import datetime

	from frappe.database.database import Row

CART = "Shopping Cart"
RESTORE_METHOD = "/api/method/webshop.webshop.abandoned_carts.reminders.restore_cart"
UNSUBSCRIBE_MESSAGE = "Unsubscribe from offers"


def send_reminders() -> None:
	"""Scheduler (hourly): remind every due cart of every store (and of no store) with reminders on."""
	filters = {"enabled": 1, "abandoned_cart_reminders": 1}
	stores = frappe.get_all("Webshop Store", filters=filters, pluck="name")
	for store in [*stores, None]:
		settings = marketing_settings(store)
		if not (settings.abandoned_cart_reminders and settings.offers_email_group):
			continue
		for cart in due_carts(store, settings):
			if is_opted_in(str(cart["contact_email"]), settings.offers_email_group):
				remind(cart, store, settings)


def due_carts(store: str | None, settings: Marketing) -> list["Row"]:
	"""``store``'s (None: no store's) open carts with items, last changed between the reminder delay and that plus
	the restore link's validity ago, not reminded of yet."""
	newest = add_to_date(now_datetime(), hours=-settings.abandoned_cart_hours)
	oldest = add_to_date(newest, days=-settings.abandoned_cart_link_days)
	filters: dict[str, object] = {
		"order_type": CART,
		"docstatus": 0,
		"total_qty": (">", 0),
		REMINDED_ON: ("is", "not set"),
		"contact_email": ("is", "set"),
		"modified": ("between", [oldest, newest]),
		"webshop_store": store if store else ("is", "not set"),
	}
	return frappe.get_all("Quotation", filters=filters, fields=["name", "contact_email"])


def remind(cart: "Row", store: str | None, settings: Marketing) -> None:
	"""Emails ``cart``'s owner its reminder (the Email Template Webshop Settings names, in the cart's language;
	fork, issue #12) and marks the cart reminded."""
	doc = frappe.get_doc("Quotation", str(cart["name"]))
	template = frappe.db.get_single_value("Webshop Settings", ABANDONED_CART_FIELD) or ABANDONED_CART_TEMPLATE
	context: dict[str, object] = {
		"cart": doc,
		"store_name": store_name(store),
		"restore_url": restore_url(str(doc.name), settings.abandoned_cart_link_days),
	}
	subject, message = render(str(template), context, cast("str | None", doc.get("language")))
	frappe.sendmail(
		recipients=[str(cart["contact_email"])],
		subject=subject,
		message=message,
		reference_doctype="Email Group",
		reference_name=settings.offers_email_group,
		unsubscribe_message=_(UNSUBSCRIBE_MESSAGE),
	)
	frappe.db.set_value("Quotation", doc.name, REMINDED_ON, now_datetime(), update_modified=False)


def sign(cart: str, expires: int) -> str:
	key = str(get_encryption_key()).encode()
	return hmac.new(key, f"{cart}|{expires}".encode(), hashlib.sha256).hexdigest()


def restore_token(cart: str, days: int) -> str:
	"""``cart`` and its expiry (``days`` from now), signed."""
	until: datetime = cast("datetime", add_to_date(now_datetime(), days=days))
	expires = int(until.timestamp())
	return f"{cart}|{expires}|{sign(cart, expires)}"


def restore_url(cart: str, days: int) -> str:
	return get_url(f"{RESTORE_METHOD}?token={quote(restore_token(cart, days))}")


def verified_cart(token: str | None) -> str | None:
	"""The cart ``token`` is for, when its signature holds and it hasn't expired; else None."""
	parts = (token or "").rsplit("|", 2)
	if len(parts) != 3 or not parts[1].isdigit():
		return None
	cart, expires, signature = parts
	if not hmac.compare_digest(signature, sign(cart, int(expires))):
		return None
	if now_datetime().timestamp() > int(expires):
		return None
	return cart


@frappe.whitelist(allow_guest=True, methods=["GET"])
def restore_cart(token: str) -> None:
	"""The reminder's link: the signed cart, still open and the logged-in user's own, becomes their current cart
	(the shop shows the latest changed one); then the cart page. A guest logs in first and comes back."""
	if frappe.session.user == "Guest":
		back = quote(f"{RESTORE_METHOD}?token={quote(token)}", safe="")
		return redirect(f"/login?redirect-to={back}")
	cart = verified_cart(token)
	if cart and frappe.db.exists(
		"Quotation",
		{"name": cart, "docstatus": 0, "order_type": CART, "contact_email": frappe.session.user},
	):
		frappe.db.set_value("Quotation", cart, "modified", now_datetime(), update_modified=False)
	return redirect("/cart")


def redirect(location: str) -> None:
	frappe.local.response["type"] = "redirect"
	frappe.local.response["location"] = location
