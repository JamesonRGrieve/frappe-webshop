# SPDX-License-Identifier: AGPL-3.0-or-later
"""Cart item checks (fork) against a real test site: the hook's checks in order, what each is given, a cart
refused on adding and on checkout with the item's row, an allowed cart saved, and desk quotations left alone.
Upstream's own cart check (a Website Item for every line) is stood down: the test items aren't published."""

from contextlib import AbstractContextManager
from typing import TYPE_CHECKING, cast
from unittest.mock import patch

import frappe
from erpnext.selling.doctype.quotation.test_quotation import make_quotation
from frappe.tests.utils import FrappeTestCase
from webshop.webshop.cart_checks import checks
from webshop.webshop.crud_events.quotation import validate_shopping_cart_items
from webshop.webshop.shopping_cart import cart

if TYPE_CHECKING:
	from erpnext.selling.doctype.quotation.quotation import Quotation

ITEM = "_Test Item"
SEEN: list[tuple[str, dict[str, object]]] = []


def refuse(item_code: str, **kwargs: object) -> str | None:
	"""A checking app's hook: the test item can't be bought online."""
	SEEN.append((item_code, kwargs))
	return "not online" if item_code == ITEM else None


def allow(item_code: str, **kwargs: object) -> str | None:
	SEEN.append((item_code, kwargs))
	return None


def registered(*paths: str) -> list[str]:
	return [f"{__name__}.{path}" for path in paths]


class TestCartItemChecks(FrappeTestCase):
	def setUp(self) -> None:
		frappe.set_user("Administrator")
		SEEN.clear()
		published = patch.object(validate_shopping_cart_items, "execute")
		published.start()
		self.addCleanup(published.stop)
		self.cart = self.new_cart()

	def new_cart(self) -> "Quotation":
		doc: Quotation = cast("Quotation", make_quotation(qty=1, do_not_save=True))
		doc.order_type = "Shopping Cart"
		return doc

	def tearDown(self) -> None:
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def using(self, *paths: str) -> AbstractContextManager[object]:
		return patch.object(checks, "checks", return_value=[frappe.get_attr(p) for p in registered(*paths)])

	def test_the_hooks_checks_in_order(self) -> None:
		with patch.object(checks.frappe, "get_hooks", return_value=registered("allow", "refuse")):
			self.assertEqual(checks.checks(), [allow, refuse])

	def test_each_check_is_given_the_cart_and_its_customer(self) -> None:
		with self.using("allow"):
			self.assertIsNone(checks.refusal(self.cart))
		self.assertEqual(SEEN, [(ITEM, {"cart": self.cart, "customer": self.cart.party_name})])
		self.assertTrue(self.cart.party_name)
		self.cart.quotation_to = "Lead"
		self.assertIsNone(checks.customer_of(self.cart), "a Lead's cart has no customer")
		self.cart.quotation_to = "Customer"
		self.cart.party_name = ""
		self.assertIsNone(checks.customer_of(self.cart))

	def test_the_first_message_refuses_with_the_row(self) -> None:
		self.cart.items[0].item_code = "_Test Item 2"
		self.cart.append("items", {"item_code": ITEM, "qty": 1, "idx": 2})
		with self.using("allow", "refuse", "refuse"):
			self.assertEqual(checks.refusal(self.cart), "Row #2: not online")
		seen = [code for code, _kwargs in SEEN]
		self.assertEqual(seen, ["_Test Item 2", "_Test Item 2", "_Test Item 2", ITEM, ITEM])

	def test_a_refused_item_is_not_added(self) -> None:
		with self.using("refuse"), self.assertRaises(frappe.ValidationError) as caught:
			self.cart.insert()
		self.assertIn("not online", str(caught.exception))
		allowed = self.new_cart()
		allowed.items[0].item_code = "_Test Item 2"
		with self.using("refuse"):
			allowed.insert()
		self.assertTrue(frappe.db.exists("Quotation", allowed.name), "an allowed cart is saved")

	def test_update_cart_shows_the_refusal(self) -> None:
		self.cart.items[0].item_code = "_Test Item 2"
		self.cart.insert()
		with (
			self.using("refuse"),
			patch.object(cart, "_get_cart_quotation", return_value=self.cart),
			patch.object(cart, "apply_cart_settings"),
			patch.object(cart, "set_cart_count"),
		):
			self.assertEqual(cart.update_cart("_Test Item 2", 2), {"name": self.cart.name})
			with self.assertRaises(frappe.ValidationError):
				cart.update_cart(ITEM, 1)

	def test_checkout_is_refused(self) -> None:
		self.cart.insert()
		with self.using("refuse"), self.assertRaises(frappe.ValidationError):
			self.cart.submit()

	def test_desk_quotations_are_not_checked(self) -> None:
		self.cart.order_type = "Sales"
		with self.using("refuse"):
			checks.refuse_items(self.cart)
		self.assertEqual(SEEN, [])
