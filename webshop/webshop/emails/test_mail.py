# SPDX-License-Identifier: AGPL-3.0-or-later
"""The shop's customer emails (fork, issue #12) against a real test site: the Email Template fixtures and Webshop
Settings' choice of them, rendering in a language from its Translation records, a cart keeping the Public Site
language it was shopped in, and the order confirmation sent only for a shop order with a template and an address."""

from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import frappe
from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order
from frappe.tests.utils import FrappeTestCase
from frappe.translate import clear_cache
from webshop.patches.add_email_templates import execute as run_email_templates_patch
from webshop.webshop.emails import mail
from webshop.webshop.emails.fields import (
	ABANDONED_CART_FIELD,
	ABANDONED_CART_TEMPLATE,
	ORDER_CONFIRMATION_FIELD,
	ORDER_CONFIRMATION_TEMPLATE,
)

if TYPE_CHECKING:
	from erpnext.selling.doctype.sales_order.sales_order import SalesOrder

test_dependencies: list[str] = ["Item", "Customer"]

LANGUAGE = "fr"
SUBJECT = "Your order {0}"
TRANSLATED = "Votre commande {0}"
EMAIL = "_test_order_mail@example.com"


class TestMail(FrappeTestCase):
	def setUp(self) -> None:
		frappe.set_user("Administrator")
		run_email_templates_patch()
		translation = {"language": LANGUAGE, "source_text": SUBJECT, "translated_text": TRANSLATED}
		frappe.get_doc({"doctype": "Translation", **translation}).insert()
		clear_cache()

	def tearDown(self) -> None:
		frappe.local.flags.pop("public_site_language", None)
		frappe.db.rollback()
		clear_cache()
		frappe.clear_document_cache("Webshop Settings", "Webshop Settings")

	def order(self, **fields: object) -> "SalesOrder":
		"""An unsubmitted Sales Order with ``fields``."""
		order: SalesOrder = make_sales_order(do_not_save=True)
		order.update(fields)
		return order.insert()

	def send(self, order: "SalesOrder") -> MagicMock:
		with patch.object(mail.frappe, "sendmail") as sendmail:
			mail.send_order_confirmation(order)
		return sendmail

	def test_the_fixtures_and_settings(self) -> None:
		for name in (ABANDONED_CART_TEMPLATE, ORDER_CONFIRMATION_TEMPLATE):
			self.assertTrue(frappe.db.exists("Email Template", name), name)
		meta = frappe.get_meta("Webshop Settings")
		self.assertTrue(meta.has_field(ABANDONED_CART_FIELD) and meta.has_field(ORDER_CONFIRMATION_FIELD))

	def test_a_template_renders_in_the_language(self) -> None:
		order = self.order()
		context: dict[str, object] = {"doc": order, "store_name": "Shop", "order_url": "/orders/x"}
		subject, message = mail.render(ORDER_CONFIRMATION_TEMPLATE, context, LANGUAGE)
		self.assertEqual(subject, TRANSLATED.format(order.name))
		self.assertIn("/orders/x", message)
		subject, _message = mail.render(ORDER_CONFIRMATION_TEMPLATE, context, None)
		self.assertEqual(subject, SUBJECT.format(order.name), "no language: the site's")

	def test_the_language_of_the_request(self) -> None:
		self.assertIsNone(mail.request_language(), "no flag and no request")
		request = MagicMock()
		request.cookies = {mail.LANGUAGE_COOKIE: "de"}
		with patch.object(mail.frappe.local, "request", request, create=True):
			self.assertEqual(mail.request_language(), "de", "the cookie on an API call")
			frappe.local.flags.public_site_language = LANGUAGE
			self.assertEqual(mail.request_language(), LANGUAGE, "the routed page's flag wins")
		frappe.local.flags.public_site_language = "_Test No Such Language"
		cart = frappe.get_doc({"doctype": "Quotation", "order_type": "Shopping Cart"})
		mail.remember_language(cart)
		self.assertIsNone(cart.get("language"), "only a language the site has")

	def test_a_cart_keeps_its_language(self) -> None:
		cart = frappe.get_doc({"doctype": "Quotation", "order_type": "Shopping Cart"})
		mail.remember_language(cart)
		self.assertIsNone(cart.get("language"), "no Public Site language: unchanged")
		frappe.local.flags.public_site_language = LANGUAGE
		mail.remember_language(cart)
		self.assertEqual(cart.get("language"), LANGUAGE)
		quote = frappe.get_doc({"doctype": "Quotation", "order_type": "Sales"})
		mail.remember_language(quote)
		self.assertIsNone(quote.get("language"), "a desk quotation is left alone")

	def test_the_order_confirmation(self) -> None:
		order = self.order(order_type="Shopping Cart", contact_email=EMAIL, language=LANGUAGE)
		self.send(order).assert_not_called()  # no template chosen
		frappe.db.set_single_value("Webshop Settings", ORDER_CONFIRMATION_FIELD, ORDER_CONFIRMATION_TEMPLATE)
		sendmail = self.send(order)
		sendmail.assert_called_once()
		kwargs = sendmail.call_args.kwargs
		self.assertEqual(kwargs["recipients"], [EMAIL])
		self.assertEqual(kwargs["subject"], TRANSLATED.format(order.name))
		self.assertEqual((kwargs["reference_doctype"], kwargs["reference_name"]), ("Sales Order", order.name))
		self.assertIn(f"/orders/{order.name}", kwargs["message"])
		self.send(self.order(contact_email=EMAIL)).assert_not_called()  # not a shop order
		self.send(self.order(order_type="Shopping Cart")).assert_not_called()  # no address

	def test_the_store_name(self) -> None:
		self.assertEqual(mail.store_name("_Test No Such Store"), mail.store_name(None))
