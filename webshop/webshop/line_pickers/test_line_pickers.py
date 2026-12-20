# SPDX-License-Identifier: AGPL-3.0-or-later
"""Line pickers (fork) against a real test site: the hook's pickers in order, the picks update_cart and the options
add accept (declared fields only, an available option for each picker), a cart line per item and picks (added,
changed and removed alone; a second line needs the selling setting, refused by name), and the picks the cart shows.
The picker's field is a Data field ERPNext's Quotation Item already has, standing in for an app's own."""

import json
from contextlib import ExitStack
from typing import TYPE_CHECKING, Protocol, cast
from unittest.mock import patch

import frappe
from erpnext.selling.doctype.quotation.test_quotation import make_quotation
from frappe.tests.utils import FrappeTestCase
from webshop.webshop.line_pickers import pickers
from webshop.webshop.line_pickers.pickers import Picker
from webshop.webshop.product_options import options
from webshop.webshop.shopping_cart import cart

if TYPE_CHECKING:
	from erpnext.selling.doctype.quotation.quotation import Quotation
	from webshop.webshop.product_options.fields import OptionLine, OptionsDocument

ITEM = "_Test Item"
FIELD = "customer_item_code"
DATE: Picker = {
	"field": FIELD,
	"label": "Date",
	"options": [
		{"value": "D1", "label": "24 December"},
		{"value": "D2", "label": "31 December"},
		{"value": "D3", "label": "Sold out", "disabled": True},
	],
}


def date_picker(item_code: str) -> list[Picker]:
	"""A picker app's hook: a date for the test item, nothing for any other."""
	return [DATE] if item_code == ITEM else []


def no_picker(_item_code: str) -> None:
	return None


def picking(cart_doc: "Quotation") -> ExitStack:
	"""The date picker registered and the cart helpers answering with ``cart_doc``."""
	stack = ExitStack()
	stack.enter_context(patch.object(pickers, "webshop_line_pickers", side_effect=date_picker))
	stack.enter_context(patch.object(cart, "_get_cart_quotation", return_value=cart_doc))
	stack.enter_context(patch.object(cart, "apply_cart_settings"))
	stack.enter_context(patch.object(cart, "set_cart_count"))
	return stack


class SinglesDatabase(Protocol):
	"""frappe.db's Single reads and writes, as MultipleItems calls them."""

	def get_single_value(self, doctype: str, fieldname: str, /, *, cache: bool) -> object: ...

	def set_single_value(self, doctype: str, fieldname: str, value: object, /) -> object: ...


class MultipleItems:
	"""Selling Settings' ``allow_multiple_items`` set inside a ``with`` and put back after it: frappe's
	change_settings, typed (the cart helpers read the setting with cache=False)."""

	def __init__(self, allowed: int) -> None:
		self.allowed = allowed
		self.before: object = 0

	def __enter__(self) -> None:
		db = cast("SinglesDatabase", frappe.db)
		self.before = db.get_single_value("Selling Settings", "allow_multiple_items", cache=False)
		db.set_single_value("Selling Settings", "allow_multiple_items", self.allowed)

	def __exit__(self, *_exc: object) -> None:
		db = cast("SinglesDatabase", frappe.db)
		db.set_single_value("Selling Settings", "allow_multiple_items", self.before)


def lines_of(doc: object) -> "list[OptionLine]":
	"""A cart's lines, typed."""
	return cast("OptionsDocument", doc).items


def picked(day: str) -> str:
	return json.dumps({FIELD: day})


class TestLinePickers(FrappeTestCase):
	def setUp(self) -> None:
		frappe.set_user("Administrator")
		self.cart: Quotation = cast("Quotation", make_quotation(qty=1, do_not_save=True))
		self.cart.insert()

	def tearDown(self) -> None:
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def lines(self) -> list[tuple[str, str, float]]:
		return [(row.item_code, str(row.get(FIELD) or ""), row.qty) for row in lines_of(self.cart)]

	def test_the_hooks_pickers_in_order(self) -> None:
		paths = [f"{__name__}.date_picker", f"{__name__}.no_picker", f"{__name__}.date_picker"]
		with patch.object(pickers.frappe, "get_hooks", return_value=paths):
			self.assertEqual(pickers.webshop_line_pickers(ITEM), [DATE, DATE])
			self.assertEqual(pickers.webshop_line_pickers("_Test Item 2"), [])

	def test_the_picks_accepted(self) -> None:
		with patch.object(pickers, "webshop_line_pickers", return_value=[DATE]):
			self.assertEqual(pickers.picked_values(ITEM, picked("D1"), 1), {FIELD: "D1"})
			self.assertEqual(pickers.picked_values(ITEM, {FIELD: "D2"}, 2), {FIELD: "D2"})
			self.assertEqual(pickers.picked_values(ITEM, picked("gone"), 0), {FIELD: "gone"}, "a removal")
			self.assertEqual(pickers.picked_values(ITEM, None, 0), {})
			for refused in ("[1]", json.dumps({"rate": 1}), "{}", picked("D3"), picked("D9")):
				with self.assertRaises(frappe.ValidationError, msg=refused):
					pickers.picked_values(ITEM, refused, 1)
		with patch.object(pickers, "webshop_line_pickers", return_value=[]):
			self.assertEqual(pickers.picked_values(ITEM, None, 1), {}, "no pickers: upstream's cart")

	def test_a_cart_line_per_pick(self) -> None:
		with picking(self.cart), MultipleItems(1):
			self.assertEqual(cart.update_cart(ITEM, 1, line_fields=picked("D1")), {"name": self.cart.name})
			cart.update_cart(ITEM, 2, line_fields=picked("D2"))
			cart.update_cart(ITEM, 3, line_fields=picked("D1"))
			self.assertEqual(self.lines(), [(ITEM, "", 1), (ITEM, "D1", 3), (ITEM, "D2", 2)])
			cart.update_cart(ITEM, 0, line_fields=picked("D2"))
			self.assertEqual(self.lines(), [(ITEM, "", 1), (ITEM, "D1", 3)], "only that line goes")

			plain, day = lines_of(self.cart)
			self.assertEqual(pickers.webshop_line_picks(day), [pickers.Pick("Date", "24 December")])
			self.assertEqual(json.loads(pickers.webshop_line_fields(day)), {FIELD: "D1"})
			self.assertEqual(pickers.webshop_line_picks(plain), [])
			self.assertEqual(pickers.webshop_line_fields(plain), "")
			day.set(FIELD, "D0")
			self.assertEqual(pickers.webshop_line_picks(day)[0].display, "D0", "an option gone: its value")

			with self.assertRaises(frappe.ValidationError):
				cart.update_cart(ITEM, 1)  # the date is required

	def test_a_second_pick_needs_the_selling_setting(self) -> None:
		with picking(self.cart), MultipleItems(0):
			with self.assertRaises(frappe.ValidationError) as refused:
				cart.update_cart(ITEM, 1, line_fields=picked("D1"))
			self.assertIn("Selling Settings", str(refused.exception))
			pickers.refuse_second_pick(lines_of(self.cart), ITEM, {})  # no picks: upstream's own check

	def test_the_options_add_takes_the_picks(self) -> None:
		with picking(self.cart), MultipleItems(1):
			options.add_to_cart_with_options(ITEM, 1, {}, picked("D1"))
			options.add_to_cart_with_options(ITEM, 2, {}, picked("D1"))
			self.assertEqual(self.lines(), [(ITEM, "", 1), (ITEM, "D1", 3)], "the same picks: added")
			with self.assertRaises(frappe.ValidationError):
				options.add_to_cart_with_options(ITEM, 1, {})
