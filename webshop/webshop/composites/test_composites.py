# SPDX-License-Identifier: AGPL-3.0-or-later
"""Composite products (fork, issue #10) against a real test site: a composite's slots, the customer's picks, one
cart line per part tied by a composite id, the composite's quantity and removal on all its lines, upstream's cart
leaving composite lines alone, a draft losing one line losing the group, and the grouped rows of the cart, the order
page and the print format."""

import json
from unittest.mock import patch

import frappe
from erpnext.selling.doctype.quotation.test_quotation import make_quotation
from frappe.tests.utils import FrappeTestCase
from webshop.patches.add_composites import execute as run_composites_patch
from webshop.webshop.composites import composite
from webshop.webshop.composites.fields import COMPOSITE_ID, COMPOSITE_ITEM, UNIT_QTY
from webshop.webshop.doctype.website_item.website_item import make_website_item
from webshop.webshop.shopping_cart import cart

test_dependencies = ["Item", "Price List", "Customer Group", "Customer"]

PC = "_Test Composite PC"
BASE = "_Test Item"
EXTRA = "_Test Item 2"


def make_composite():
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
	name = (
		frappe.db.get_value("Website Item", {"item_code": PC})
		or make_website_item(frappe.get_doc("Item", PC))[0]
	)
	web_item = frappe.get_doc("Website Item", name)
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


def draft_cart(lines=None):
	"""A saved draft Quotation standing in for the cart, of ``lines`` (one _Test Item 2 unless given)."""
	quotation = make_quotation(item_code=EXTRA, qty=1, do_not_save=True)
	if lines is not None:
		quotation.set("items", lines)
	return quotation.insert()


class TestComposites(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		run_composites_patch()
		self.web_item = make_composite()
		self.cart = draft_cart()
		self.patches = [
			patch.object(cart, "_get_cart_quotation", side_effect=lambda *args: self.cart),
			patch.object(cart, "apply_cart_settings"),
			patch.object(cart, "set_cart_count"),
		]
		for patcher in self.patches:
			patcher.start()

	def tearDown(self):
		for patcher in self.patches:
			patcher.stop()
		frappe.db.rollback()

	def add(self, qty=1, choices=None):
		choices = choices or {"Base": BASE, "Extra": EXTRA}
		return composite.add_composite_to_cart(PC, json.dumps(choices), qty)["composite_id"]

	def lines(self, composite_id):
		rows = [row for row in self.cart.items if row.get(COMPOSITE_ID) == composite_id]
		return sorted((row.item_code, row.qty) for row in rows)

	def test_the_patch_adds_the_fields(self):
		self.assertTrue(frappe.get_meta("Website Item").has_field("composite_choices"))
		self.assertTrue(frappe.get_meta("Sales Order Item").has_field(COMPOSITE_ID))

	def test_the_slots(self):
		slots = composite.webshop_composite_slots(PC)
		shape = [(s.slot, s.required, len(s.choices)) for s in slots]
		self.assertEqual(shape, [("Base", True, 2), ("Extra", False, 1)])
		self.assertEqual(slots[1].choices[0].qty, 2)
		self.assertEqual(composite.webshop_composite_slots(BASE), [])

	def test_picks_are_checked(self):
		for chosen in ({"Extra": EXTRA}, {"Base": BASE, "Lid": EXTRA}, {"Base": PC}):
			with self.assertRaises(frappe.ValidationError, msg=str(chosen)):
				composite.pick(self.web_item.name, chosen)
		with patch.object(composite, "slots_of", return_value={"Extra": (False, [])}):
			with self.assertRaises(frappe.ValidationError):
				composite.pick(self.web_item.name, {})

	def test_each_part_is_its_own_line(self):
		composite_id = self.add(qty=2)
		self.assertEqual(self.lines(composite_id), [(BASE, 2), (EXTRA, 4)])
		row = self.cart.items[-1]
		self.assertEqual((row.get(COMPOSITE_ITEM), row.get(UNIT_QTY)), (self.web_item.name, 2))
		self.assertEqual(self.cart.items[0].get(COMPOSITE_ID), None, "the cart's own line is untouched")
		with self.assertRaises(frappe.ValidationError):
			composite.add_composite_to_cart(BASE, "{}")
		with self.assertRaises(frappe.ValidationError):
			composite.add_composite_to_cart(PC, "[1]")

	def test_the_composite_quantity_and_removal(self):
		composite_id = self.add()
		composite.update_composite(composite_id, 3)
		self.assertEqual(self.lines(composite_id), [(BASE, 3), (EXTRA, 6)])
		composite.update_composite(composite_id, 0)
		self.assertEqual(self.lines(composite_id), [])
		with self.assertRaises(frappe.ValidationError):
			composite.update_composite(composite_id, 1)

	def test_removing_the_last_composite_deletes_the_cart(self):
		self.cart.set("items", [])
		composite_id = self.add()
		name = self.cart.name
		self.assertEqual(composite.update_composite(composite_id, 0), {"name": None})
		self.assertFalse(frappe.db.exists("Quotation", name))

	def test_upstreams_cart_leaves_composite_lines_alone(self):
		composite_id = self.add()
		cart.update_cart(BASE, 5)
		own = [row for row in self.cart.items if not row.get(COMPOSITE_ID)]
		standalone = [row.qty for row in own if row.item_code == BASE]
		self.assertEqual((standalone, self.lines(composite_id)), ([5], [(BASE, 1), (EXTRA, 2)]))
		cart.update_cart(BASE, 0)
		self.assertEqual(self.lines(composite_id), [(BASE, 1), (EXTRA, 2)])

	def test_a_draft_losing_a_line_loses_the_group(self):
		composite_id = self.add()
		self.cart.reload()
		kept = [row for row in self.cart.items if row.item_code != BASE or not row.get(COMPOSITE_ID)]
		self.cart.set("items", kept)
		self.cart.save()
		self.assertEqual(self.lines(composite_id), [])
		self.assertEqual(len(self.cart.items), 1, "the cart's own line stays")

	def test_the_composites_own_item_isnt_sold_in_the_cart(self):
		line = frappe._dict(idx=1, item_code=PC, item_name=PC)
		doc = frappe._dict(order_type="Shopping Cart", items=[line])
		with self.assertRaises(frappe.ValidationError):
			composite.refuse_bare_composites(doc)
		doc.order_type = "Sales"
		composite.refuse_bare_composites(doc)

	def test_the_grouped_rows(self):
		composite_id = self.add(qty=2)
		self.cart.reload()
		first, second = [row for row in self.cart.items if row.get(COMPOSITE_ID) == composite_id]
		group = composite.webshop_composite_group(self.cart, first)
		self.assertEqual((group.qty, group.amount), (2, first.amount + second.amount))
		self.assertEqual((group.name, len(group.lines)), (self.web_item.web_item_name, 2))
		self.assertIsNone(composite.webshop_composite_group(self.cart, second))
		self.assertIsNone(composite.webshop_composite_group(self.cart, self.cart.items[0]))
		context = {"doc": self.cart, "d": first, "cart_settings": frappe._dict(enable_checkout=1)}
		for template in (
			"templates/includes/cart/composite_row.html",
			"templates/includes/order/composite_line.html",
			"templates/print/grouped_order.html",
		):
			self.assertIn(self.web_item.web_item_name, frappe.render_template(template, context), template)
