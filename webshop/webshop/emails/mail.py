# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (languages, issue #12): the shop's customer emails in the customer's language.

Each email is an Email Template (shipped as a fixture, chosen in Webshop Settings, so staff edit its text) rendered
with ``frappe.local.lang`` set to the document's ``language`` (``print_language``), so ``_()`` in it finds the
Translation records a translator added. A cart takes the language it was shopped in (``remember_language``: the
Public Site language frappe-public-site-router chose for the request) onto ERPNext's own ``language`` field, which
the order made from it keeps. Mail goes through Frappe's queue."""

from typing import TYPE_CHECKING, cast

import frappe
from frappe.translate import print_language
from frappe.utils.data import get_url
from webshop.webshop.emails.fields import ORDER_CONFIRMATION_FIELD

if TYPE_CHECKING:
	from frappe.email.doctype.email_template.email_template import EmailTemplate
	from frappe.model.document import Document

CART = "Shopping Cart"
LANGUAGE_COOKIE = "preferred_language"


def render(template: str, context: dict[str, object], language: str | None) -> tuple[str, str]:
	"""The Email Template ``template``'s subject and message rendered with ``context`` in ``language`` (None: the
	site's)."""
	doc = cast("EmailTemplate", frappe.get_cached_doc("Email Template", template))
	body = doc.response_html if doc.use_html else doc.response
	with print_language(language or None):
		subject = frappe.render_template(doc.subject or "", context)
		message = frappe.render_template(body or "", context)
	return subject, message


def store_name(store: str | None) -> str:
	"""The shop's name as an email gives it: the store's, else the website's."""
	name = store and frappe.db.get_value("Webshop Store", store, "store_name")
	return str(name or frappe.db.get_single_value("Website Settings", "app_name") or "")


def request_language() -> str | None:
	"""The Public Site language of this request: the router's flag on a page, else (the cart's API calls are not
	routed pages) the ``preferred_language`` cookie the router set on the visitor's last page."""
	language = frappe.local.flags.get("public_site_language")
	request = getattr(frappe.local, "request", None)
	if not language and request is not None:
		language = request.cookies.get(LANGUAGE_COOKIE)
	return str(language) if language else None


def remember_language(doc: "Document", _method: str | None = None) -> None:
	"""Quotation ``before_validate``: a cart saved on a request in a Public Site language keeps that language
	(only a language the site has, so a forged cookie can't set a stray value)."""
	language = request_language()
	if doc.get("order_type") == CART and language and frappe.db.exists("Language", language):
		doc.set("language", language)


def send_order_confirmation(doc: "Document", _method: str | None = None) -> None:
	"""Sales Order ``on_submit``: an order placed in the shop is confirmed to its customer, by the Email Template
	Webshop Settings names (none: no email), in the order's language."""
	template = frappe.db.get_single_value("Webshop Settings", ORDER_CONFIRMATION_FIELD)
	recipient = doc.get("contact_email")
	if doc.get("order_type") != CART or not template or not recipient:
		return
	context: dict[str, object] = {
		"doc": doc,
		"store_name": store_name(cast("str | None", doc.get("webshop_store"))),
		"order_url": get_url(f"/orders/{doc.name}"),
	}
	subject, message = render(str(template), context, cast("str | None", doc.get("language")))
	frappe.sendmail(
		recipients=[str(recipient)],
		subject=subject,
		message=message,
		reference_doctype=doc.doctype,
		reference_name=doc.name,
	)
