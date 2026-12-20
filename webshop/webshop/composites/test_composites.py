# SPDX-License-Identifier: AGPL-3.0-or-later
"""Composite products (fork, issue #10) against a real test site: a composite's slots, the customer's picks, one
cart line per part tied by a composite id, the composite's quantity and removal on all its lines, upstream's cart
leaving composite lines alone, a draft losing one line losing the group, and the grouped rows of the cart, the order
page and the print format."""

import json
from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import TYPE_CHECKING, cast
from unittest.mock import patch

import frappe
from erpnext.selling.doctype.quotation.test_quotation import make_quotation
from frappe.tests import utils as frappe_test_utils
from frappe.tests.utils import FrappeTestCase
from webshop.patches.add_composites import execute as run_composites_patch
from webshop.webshop.composites import composite
from webshop.webshop.composites.fields import COMPOSITE_ID, COMPOSITE_ITEM, UNIT_QTY
from webshop.webshop.doctype.webshop_store.test_coupon_code_store import website_item_of
from webshop.webshop.shopping_cart import cart

if TYPE_CHECKING:
	from unittest.mock import AsyncMock, MagicMock, _patch

	from erpnext.selling.doctype.quotation.quotation import Quotation
	from frappe.model.document import Document
	from webshop.webshop.composites.fields import CompositeDocument, CompositeLine

test_dependencies: list[str] = ["Item", "Price List", "Customer Group", "Customer"]
change_settings: Callable[..., AbstractContextManager[object]] = cast(
	"Callable[..., AbstractContextManager[object]]", frappe_test_utils.change_settings
)

PC = "_Test Composite PC"
BASE = "_Test Item"
EXTRA = "_Test Item 2"


def make_composite() -> "Document":
	if not frappe.db.exists("Item", PC):
		item = {
			"doctype": "Item",
			"item_code": PC,
			"item_name": PC,
			"item_group": "_Test Item Group",
			"stock_uom": "_Test UOM",
			"is_stock_item": 0,
		}
		frappe.get_doc(item).insert()
	web_item = frappe.get_doc("Website Item", website_item_of(PC))
	web_item.set(
		"composite_choices",
		[
			{"slot": "Base", "item_code": BASE, "qty": 1, "required": 1},
			{"slot": "Base", "item_code": EXTRA, "qty": 1},
			{"slot": "Extra", "item_code": EXTRA, "qty": 2},
		],
	)
	web_item.save()
	return web_item


def draft_cart(lines: list[dict[str, object]] | None = None) -> "Quotation":
	"""A saved draft Quotation standing in for the cart, of ``lines`` (one _Test Item 2 unless given)."""
	quotation: Quotation = make_quotation(item_code=EXTRA, qty=1, do_not_save=True)
	if lines is not None:
		quotation.set("items", lines)
	return quotation.insert()


class TestComposites(FrappeTestCase):
	web_item_name: str
	web_item_title: str
	cart: "Quotation"
	patches: list["_patch[MagicMock | AsyncMock]"]

	def setUp(self) -> None:
		frappe.set_user("Administrator")
		# A part may also be in the cart on its own line, or in another composite: the same item on several lines.
		self.enterContext(change_settings("Selling Settings", {"allow_multiple_items": 1}))
		run_composites_patch()
		web_item = make_composite()
		self.web_item_name = str(web_item.name)
		self.web_item_title = str(web_item.get("web_item_name"))
		self.cart = draft_cart()
		self.patches = [
			patch.object(cart, "_get_cart_quotation", return_value=self.cart),
			patch.object(cart, "apply_cart_settings"),
			patch.object(cart, "set_cart_count"),
		]
		for patcher in self.patches:
			patcher.start()

	def tearDown(self) -> None:
		for patcher in self.patches:
			patcher.stop()
		frappe.db.rollback()

	def add(self, qty: float = 1, choices: dict[str, str] | None = None) -> str:
		choices = choices or {"Base": BASE, "Extra": EXTRA}
		return composite.add_composite_to_cart(PC, json.dumps(choices), qty)["composite_id"]

	def lines(self, composite_id: str) -> list[tuple[str, float]]:
		rows = [row for row in self.cart.items if row.get(COMPOSITE_ID) == composite_id]
		return sorted((str(row.item_code), row.qty) for row in rows)

	def test_the_patch_adds_the_fields(self) -> None:
		self.assertTrue(frappe.get_meta("Website Item").has_field("composite_choices"))
		self.assertTrue(frappe.get_meta("Sales Order Item").has_field(COMPOSITE_ID))

	def test_the_slots(self) -> None:
		slots = composite.webshop_composite_slots(PC)
		shape = [(s.slot, s.required, len(s.choices)) for s in slots]
		self.assertEqual(shape, [("Base", True, 2), ("Extra", False, 1)])
		self.assertEqual(slots[1].choices[0].qty, 2)
		self.assertEqual(composite.webshop_composite_slots(BASE), [])

	def test_picks_are_checked(self) -> None:
		for chosen in ({"Extra": EXTRA}, {"Base": BASE, "Lid": EXTRA}, {"Base": PC}):
			with self.assertRaises(frappe.ValidationError, msg=str(chosen)):
				composite.pick(self.web_item_name, chosen)
		with patch.object(composite, "slots_of", return_value={"Extra": (False, [])}):
			with self.assertRaises(frappe.ValidationError):
				composite.pick(self.web_item_name, {})

	def test_a_repeated_part_needs_the_selling_setting(self) -> None:
		with change_settings("Selling Settings", {"allow_multiple_items": 0}):
			composite_id = self.add(choices={"Base": BASE})
			self.assertEqual(self.lines(composite_id), [(BASE, 1)], "no part repeats the cart's own line")
			with self.assertRaises(frappe.ValidationError) as refused:
				self.add()
		self.assertIn("is already in the cart", str(refused.exception), "the app's refusal, not ERPNext's")

	def test_each_part_is_its_own_line(self) -> None:
		composite_id = self.add(qty=2)
		self.assertEqual(self.lines(composite_id), [(BASE, 2), (EXTRA, 4)])
		row = self.cart.items[-1]
		self.assertEqual((row.get(COMPOSITE_ITEM), row.get(UNIT_QTY)), (self.web_item_name, 2))
		self.assertEqual(self.cart.items[0].get(COMPOSITE_ID), None, "the cart's own line is untouched")
		with self.assertRaises(frappe.ValidationError):
			composite.add_composite_to_cart(BASE, "{}")
		with self.assertRaises(frappe.ValidationError):
			composite.add_composite_to_cart(PC, "[1]")

	def test_the_composite_quantity_and_removal(self) -> None:
		composite_id = self.add()
		composite.update_composite(composite_id, 3)
		self.assertEqual(self.lines(composite_id), [(BASE, 3), (EXTRA, 6)])
		composite.update_composite(composite_id, 0)
		self.assertEqual(self.lines(composite_id), [])
		with self.assertRaises(frappe.ValidationError):
			composite.update_composite(composite_id, 1)

	def test_removing_the_last_composite_deletes_the_cart(self) -> None:
		self.cart.set("items", [])
		composite_id = self.add()
		name = self.cart.name
		self.assertEqual(composite.update_composite(composite_id, 0), {"name": None})
		self.assertFalse(frappe.db.exists("Quotation", name))

	def test_upstreams_cart_leaves_composite_lines_alone(self) -> None:
		composite_id = self.add()
		cart.update_cart(BASE, 5)
		own = [row for row in self.cart.items if not row.get(COMPOSITE_ID)]
		standalone = [row.qty for row in own if row.item_code == BASE]
		self.assertEqual((standalone, self.lines(composite_id)), ([5], [(BASE, 1), (EXTRA, 2)]))
		cart.update_cart(BASE, 0)
		self.assertEqual(self.lines(composite_id), [(BASE, 1), (EXTRA, 2)])

	def test_a_draft_losing_a_line_loses_the_group(self) -> None:
		composite_id = self.add()
		self.cart.reload()
		kept = [row for row in self.cart.items if row.item_code != BASE or not row.get(COMPOSITE_ID)]
		self.cart.set("items", kept)
		self.cart.save()
		self.assertEqual(self.lines(composite_id), [])
		self.assertEqual(len(self.cart.items), 1, "the cart's own line stays")

	def test_the_composites_own_item_isnt_sold_in_the_cart(self) -> None:
		line = {"idx": 1, "item_code": PC, "item_name": PC}
		doc = frappe.get_doc({"doctype": "Quotation", "order_type": "Shopping Cart", "items": [line]})
		with self.assertRaises(frappe.ValidationError):
			composite.refuse_bare_composites(doc)
		doc.set("order_type", "Sales")
		composite.refuse_bare_composites(doc)

	def test_the_grouped_rows(self) -> None:
		composite_id = self.add(qty=2)
		self.cart.reload()
		doc: CompositeDocument = cast("CompositeDocument", self.cart)
		lines = [cast("CompositeLine", row) for row in self.cart.items]
		first, second = [row for row in lines if row.webshop_composite_id == composite_id]
		group = composite.webshop_composite_group(doc, first)
		assert group is not None
		self.assertEqual((group.qty, group.amount), (2, first.amount + second.amount))
		self.assertEqual((group.name, len(group.lines)), (self.web_item_title, 2))
		self.assertIsNone(composite.webshop_composite_group(doc, second))
		self.assertIsNone(composite.webshop_composite_group(doc, lines[0]))
		context = {"doc": self.cart, "d": first, "cart_settings": {"enable_checkout": 1}}
		for template in (
			"templates/includes/cart/composite_row.html",
			"templates/includes/order/composite_line.html",
			"templates/print/grouped_order.html",
		):
			self.assertIn(self.web_item_title, str(frappe.render_template(template, context)), template)
