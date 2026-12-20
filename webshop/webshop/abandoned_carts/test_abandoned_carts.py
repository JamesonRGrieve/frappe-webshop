# SPDX-License-Identifier: AGPL-3.0-or-later
"""Abandoned cart reminders (fork, issue #16) against a real test site: consent only by ticking "Email me offers",
unsubscribes (the list's own and global) honoured, one reminder per due cart of a store with reminders on, and the
signed, expiring restore link."""

from datetime import datetime
from typing import TYPE_CHECKING, cast
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils.data import add_to_date, now_datetime
from webshop.patches.add_abandoned_carts import execute as run_abandoned_carts_patch
from webshop.templates.pages import cart as cart_page
from webshop.tests.typed_helpers import page_context
from webshop.webshop.abandoned_carts import consent, reminders
from webshop.webshop.abandoned_carts.fields import REMINDED_ON
from webshop.webshop.doctype.webshop_store.test_webshop_store import make_store
from webshop.webshop.emails.fields import ABANDONED_CART_TEMPLATE
from webshop.webshop.emails.mail import render

if TYPE_CHECKING:
	from erpnext.selling.doctype.quotation.quotation import Quotation

test_dependencies: list[str] = ["Customer", "Item", "Price List", "Customer Group", "Currency Exchange"]

GROUP = "_Test Webshop Offers"
OTHER_GROUP = "_Test Webshop Other Offers"
STORE = "_Test Offers Store"
EMAIL = "test_offers@example.com"


def make_group(name: str) -> str:
	if not frappe.db.exists("Email Group", name):
		frappe.get_doc({"doctype": "Email Group", "title": name}).insert()
	return name


def make_user(email: str = EMAIL) -> str:
	if not frappe.db.exists("User", email):
		user = {"doctype": "User", "email": email, "first_name": "Offers", "send_welcome_email": 0}
		frappe.get_doc(user).insert()
	return email


def unsubscribe(email: str, group: str | None = None, doctype: str = "Email Group") -> None:
	fields: dict[str, object] = {"global_unsubscribe": 1}
	if group:
		fields = {"reference_doctype": doctype, "reference_name": group}
	frappe.get_doc({"doctype": "Email Unsubscribe", "email": email, **fields}).insert()


def make_cart(store: str | None = None, email: str = EMAIL, hours_ago: int = 30) -> str:
	"""A cart Quotation of ``email``, last changed ``hours_ago``."""
	from erpnext.selling.doctype.quotation.test_quotation import make_quotation

	quotation: Quotation = make_quotation(company="_Test Company", do_not_save=True)
	quotation.update({"contact_email": email, "webshop_store": store})
	quotation.insert()
	quotation.db_set("order_type", "Shopping Cart", update_modified=False)
	changed = add_to_date(now_datetime(), hours=-hours_ago)
	frappe.db.set_value("Quotation", str(quotation.name), "modified", changed, update_modified=False)
	return str(quotation.name)


def modified(cart: str) -> datetime:
	return cast("datetime", frappe.db.get_value("Quotation", cart, "modified"))


class TestConsent(FrappeTestCase):
	def setUp(self) -> None:
		frappe.set_user("Administrator")
		make_group(GROUP)
		make_user()

	def tearDown(self) -> None:
		frappe.set_user("Administrator")
		frappe.db.rollback()
		frappe.clear_document_cache("Webshop Settings", "Webshop Settings")

	def test_the_patch_adds_the_fields(self) -> None:
		run_abandoned_carts_patch()
		self.assertTrue(frappe.get_meta("Webshop Settings").has_field("abandoned_cart_reminders"))
		self.assertTrue(frappe.get_meta("Quotation").has_field(REMINDED_ON))

	def test_reminders_are_off_by_default(self) -> None:
		for doctype in ("Webshop Settings", "Webshop Store"):
			field = frappe.get_meta(doctype).get_field("abandoned_cart_reminders")
			self.assertEqual(field.default if field else None, "0", doctype)

	def test_only_a_tick_joins_the_list(self) -> None:
		frappe.db.set_single_value("Webshop Settings", "offers_email_group", GROUP)
		self.assertFalse(consent.is_opted_in(EMAIL, GROUP), "an account isn't on the list by itself")
		self.assertTrue(consent.offers_available())
		frappe.set_user(EMAIL)
		self.assertTrue(consent.subscribe_to_offers())
		frappe.set_user("Administrator")
		self.assertTrue(consent.is_opted_in(EMAIL, GROUP))
		membership = {"email": EMAIL, "email_group": GROUP}
		self.assertEqual(frappe.db.count(consent.MEMBER, membership), 1, "the member record is the consent")
		frappe.set_user(EMAIL)
		consent.subscribe_to_offers()
		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.count(consent.MEMBER, membership), 1, "a second tick adds nothing")

	def test_the_cart_page_offers_the_box(self) -> None:
		context: frappe._dict[str, object] = frappe._dict()
		with (
			patch.object(cart_page, "get_cart_quotation", return_value={"doc": None}),
			patch.object(cart_page, "offers_available", return_value=True),
		):
			page_context(cart_page, context)
		self.assertTrue(context.offers_available)

	def test_a_guest_cant_subscribe(self) -> None:
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			consent.subscribe_to_offers()

	def test_no_list_no_offers(self) -> None:
		frappe.db.set_single_value("Webshop Settings", "offers_email_group", None)
		self.assertFalse(consent.offers_available())
		frappe.set_user(EMAIL)
		self.assertFalse(consent.subscribe_to_offers())

	def test_unticking_withdraws(self) -> None:
		frappe.db.set_single_value("Webshop Settings", "offers_email_group", GROUP)
		consent.add_member(GROUP, EMAIL)
		frappe.set_user(EMAIL)
		consent.withdraw_offers()
		frappe.set_user("Administrator")
		self.assertFalse(consent.is_opted_in(EMAIL, GROUP))

	def test_unsubscribing_from_the_list(self) -> None:
		make_group(OTHER_GROUP)
		consent.add_member(GROUP, EMAIL)
		consent.add_member(OTHER_GROUP, EMAIL)
		unsubscribe(EMAIL, GROUP)
		self.assertFalse(consent.is_opted_in(EMAIL, GROUP))
		self.assertTrue(consent.is_opted_in(EMAIL, OTHER_GROUP), "only that list")
		membership = {"email": EMAIL, "email_group": GROUP}
		self.assertEqual(frappe.db.get_value(consent.MEMBER, membership, "unsubscribed"), 1)

	def test_a_new_tick_after_unsubscribing_is_a_new_consent(self) -> None:
		first = consent.add_member(GROUP, EMAIL)
		unsubscribe(EMAIL, GROUP)
		second = consent.add_member(GROUP, EMAIL)
		self.assertNotEqual(first, second)
		self.assertTrue(consent.is_opted_in(EMAIL, GROUP))

	def test_a_global_unsubscribe_is_honoured(self) -> None:
		consent.add_member(GROUP, EMAIL)
		unsubscribe(EMAIL)
		self.assertFalse(consent.is_opted_in(EMAIL, GROUP))
		consent.add_member(GROUP, EMAIL)
		self.assertFalse(consent.is_opted_in(EMAIL, GROUP), "a tick doesn't undo a global unsubscribe")

	def test_unrelated_unsubscribes_are_ignored(self) -> None:
		consent.add_member(GROUP, EMAIL)
		unsubscribe(EMAIL, EMAIL, doctype="User")
		self.assertTrue(consent.is_opted_in(EMAIL, GROUP))
		self.assertFalse(consent.is_opted_in(None, GROUP))

	def test_a_store_has_its_own_list(self) -> None:
		store = make_store(STORE, "_Test Company", "_Test Price List", offers_email_group=GROUP)
		self.assertEqual(consent.marketing_settings(str(store.name)).offers_email_group, GROUP)
		self.assertEqual(consent.marketing_settings("_Test No Such Store"), consent.Marketing())


class TestReminders(FrappeTestCase):
	def setUp(self) -> None:
		frappe.set_user("Administrator")
		make_group(GROUP)
		make_user()
		settings = {"offers_email_group": GROUP, "abandoned_cart_reminders": 1, "abandoned_cart_hours": 24}
		for field, value in {**settings, "abandoned_cart_link_days": 7}.items():
			frappe.db.set_single_value("Webshop Settings", field, value)

	def tearDown(self) -> None:
		frappe.set_user("Administrator")
		frappe.db.rollback()
		frappe.clear_document_cache("Webshop Settings", "Webshop Settings")

	def send(self) -> MagicMock:
		with patch.object(reminders.frappe, "sendmail") as sendmail:
			reminders.send_reminders()
		return sendmail

	def test_a_due_cart_of_an_opted_in_customer_is_reminded_once(self) -> None:
		consent.add_member(GROUP, EMAIL)
		cart = make_cart()
		sendmail = self.send()
		sendmail.assert_called_once()
		kwargs = sendmail.call_args.kwargs
		self.assertEqual(kwargs["recipients"], [EMAIL])
		self.assertEqual((kwargs["reference_doctype"], kwargs["reference_name"]), ("Email Group", GROUP))
		self.assertTrue(kwargs["unsubscribe_message"], "Frappe adds the unsubscribe link only with a message")
		self.assertIn(cart, kwargs["message"], "the restore link")
		self.assertTrue(kwargs["subject"], "the Email Template's subject")
		self.assertTrue(frappe.db.get_value("Quotation", cart, REMINDED_ON))
		self.send().assert_not_called()

	def test_no_consent_no_reminder(self) -> None:
		make_cart()
		self.send().assert_not_called()

	def test_reminders_off(self) -> None:
		consent.add_member(GROUP, EMAIL)
		make_cart()
		frappe.db.set_single_value("Webshop Settings", "abandoned_cart_reminders", 0)
		self.send().assert_not_called()

	def test_only_carts_in_the_window(self) -> None:
		consent.add_member(GROUP, EMAIL)
		make_cart(hours_ago=2)
		make_cart(hours_ago=24 * 30)
		self.send().assert_not_called()

	def test_a_stores_carts_follow_its_settings(self) -> None:
		consent.add_member(GROUP, EMAIL)
		frappe.db.set_single_value("Webshop Settings", "abandoned_cart_reminders", 0)
		make_store(
			STORE,
			"_Test Company",
			"_Test Price List",
			offers_email_group=GROUP,
			abandoned_cart_reminders=1,
			abandoned_cart_hours=24,
			abandoned_cart_link_days=7,
		)
		cart = make_cart(store=STORE)
		sendmail = self.send()
		sendmail.assert_called_once()
		self.assertIn(STORE, sendmail.call_args.kwargs["message"], "the store's name")
		self.assertTrue(frappe.db.get_value("Quotation", cart, REMINDED_ON))

	def test_the_email_renders(self) -> None:
		cart = frappe.get_doc("Quotation", make_cart())
		context: dict[str, object] = {"cart": cart, "store_name": "Shop", "restore_url": "/r"}
		_subject, html = render(ABANDONED_CART_TEMPLATE, context, None)
		self.assertIn(str(cart.items[0].item_name), html)
		self.assertIn('href="/r"', html)


class TestRestoreLink(FrappeTestCase):
	def setUp(self) -> None:
		frappe.set_user("Administrator")
		make_user()

	def tearDown(self) -> None:
		frappe.set_user("Administrator")
		frappe.db.rollback()
		frappe.local.response.pop("type", None)
		frappe.local.response.pop("location", None)

	def test_tokens(self) -> None:
		token = reminders.restore_token("QTN-1|x", 7)
		self.assertEqual(reminders.verified_cart(token), "QTN-1|x")
		cart, expires, signature = token.rsplit("|", 2)
		self.assertIsNone(reminders.verified_cart(f"QTN-2|{expires}|{signature}"), "another cart")
		self.assertIsNone(reminders.verified_cart(f"{cart}|{int(expires) + 1}|{signature}"), "a later expiry")
		self.assertIsNone(reminders.verified_cart(reminders.restore_token("QTN-1", -1)), "expired")
		self.assertIsNone(reminders.verified_cart("nonsense"))
		self.assertIsNone(reminders.verified_cart(None))

	def test_a_guest_logs_in_first(self) -> None:
		frappe.set_user("Guest")
		reminders.restore_cart("QTN|1|sig")
		self.assertEqual(frappe.local.response["type"], "redirect")
		self.assertTrue(frappe.local.response["location"].startswith("/login?redirect-to="))

	def test_the_owner_gets_the_cart_back(self) -> None:
		cart = make_cart()
		before = modified(cart)
		frappe.set_user(EMAIL)
		reminders.restore_cart(reminders.restore_token(cart, 7))
		frappe.set_user("Administrator")
		self.assertGreater(modified(cart), before)
		self.assertEqual(frappe.local.response["location"], "/cart")

	def test_someone_elses_cart_is_left_alone(self) -> None:
		cart = make_cart(email="someone_else@example.com")
		before = modified(cart)
		frappe.set_user(EMAIL)
		reminders.restore_cart(reminders.restore_token(cart, 7))
		frappe.set_user("Administrator")
		self.assertEqual(modified(cart), before)
		self.assertEqual(frappe.local.response["location"], "/cart")
