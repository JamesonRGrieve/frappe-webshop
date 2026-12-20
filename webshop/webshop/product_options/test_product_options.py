# SPDX-License-Identifier: AGPL-3.0-or-later
"""Product options (fork, issue #9) against a real test site: the options a product offers, the checks on a
customer's choice (choices, dates, text, private uploaded files), their price on the Quotation line and on the Sales
Order made from it, saved again without adding them twice, the product page's add-to-cart (a line per
configuration) and the cart row's quantity and removal."""

import json
from contextlib import ExitStack
from typing import TYPE_CHECKING, cast
from unittest.mock import patch

import frappe
from erpnext.selling.doctype.quotation.quotation import make_sales_order
from erpnext.selling.doctype.quotation.test_quotation import make_quotation
from frappe.tests.utils import FrappeTestCase
from frappe.utils.data import add_days, nowdate
from webshop.patches.add_product_options import execute as run_product_options_patch
from webshop.webshop.composites.fields import is_upstream_line
from webshop.webshop.doctype.webshop_store.test_coupon_code_store import website_item_of
from webshop.webshop.line_pickers.test_line_pickers import MultipleItems, lines_of
from webshop.webshop.product_options import options
from webshop.webshop.product_options.fields import BASE_RATE, OPTIONS, OPTIONS_RATE
from webshop.webshop.product_options.options import Choice

if TYPE_CHECKING:
	from erpnext.selling.doctype.quotation.quotation import Quotation
	from frappe.core.doctype.file.file import File
	from frappe.model.document import Document
	from webshop.webshop.product_options.fields import OptionLine, OptionsDocument

test_dependencies: list[str] = ["Item", "Price List", "Customer Group", "Customer"]

ITEM = "_Test Item"
COLOUR = "_Test Option Colour"
ENGRAVING = "_Test Option Engraving"
DELIVERY = "_Test Option Delivery"
ARTWORK = "_Test Option Artwork"


def make_option(name: str, option_type: str, **fields: object) -> "Document":
	if frappe.db.exists(options.OPTION, name):
		frappe.delete_doc(options.OPTION, name, force=True)
	doc = {"doctype": options.OPTION, "option_name": name, "option_type": option_type, **fields}
	return frappe.get_doc(doc).insert()


def pdf(padding: int = 0) -> bytes:
	"""A minimal well-formed PDF (no pages), ``padding`` bytes of comment larger: Frappe reads an uploaded PDF
	for script, so a bare header won't upload."""
	parts = [b"%PDF-1.4\n" + (b"%" + b"x" * padding + b"\n" if padding else b"")]
	offsets: list[int] = []
	objects = (b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [] /Count 0 >>")
	for number, body in enumerate(objects, 1):
		offsets.append(sum(map(len, parts)))
		parts.append(b"%d 0 obj\n%s\nendobj\n" % (number, body))
	xref = sum(map(len, parts))
	entries = b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
	parts.append(b"xref\n0 3\n0000000000 65535 f \n" + entries)
	parts.append(b"trailer\n<< /Size 3 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % xref)
	return b"".join(parts)


def private_file(name: str = "art.pdf", content: bytes | None = None) -> File:
	content = pdf() if content is None else content
	doc = {"doctype": "File", "file_name": name, "content": content, "is_private": 1}
	return cast("File", frappe.get_doc(doc).insert())


def file_url(file: File) -> str:
	return str(file.file_url)


def new_quotation(qty: float) -> "Quotation":
	quotation: Quotation = cast("Quotation", make_quotation(qty=qty, do_not_save=True))
	return quotation


def option_line(options_json: str) -> "OptionLine":
	"""An unsaved Quotation line keeping ``options_json`` as its options."""
	return cast("OptionLine", frappe.get_doc({"doctype": "Quotation Item", OPTIONS: options_json}))


def quotation_with(choices: list[Choice], price: float = 100) -> "Quotation":
	"""A Quotation of 2 x _Test Item at a price list rate of ``price``, with ``choices`` on its line."""
	quotation = new_quotation(2)
	lines_of(quotation)[0].price_list_rate = price
	lines_of(quotation)[0].set(OPTIONS, json.dumps(choices))
	return quotation.insert()


FLAT: Choice = {
	"option": COLOUR,
	"label": "Colour",
	"type": "Select",
	"value": "Red",
	"price_type": "Flat",
	"price_modifier": 10,
}
PERCENT: Choice = {
	"option": ENGRAVING,
	"label": "Gift",
	"type": "Text",
	"value": "Hi",
	"price_type": "Percentage",
	"price_modifier": 10,
}


def in_cart(cart: "Quotation") -> ExitStack:
	"""The cart helpers answering with ``cart``."""
	stack = ExitStack()
	stack.enter_context(patch.object(options.cart, "_get_cart_quotation", return_value=cart))
	stack.enter_context(patch.object(options.cart, "apply_cart_settings"))
	stack.enter_context(patch.object(options.cart, "set_cart_count"))
	return stack


class TestProductOptions(FrappeTestCase):
	def setUp(self) -> None:
		frappe.set_user("Administrator")
		run_product_options_patch()
		colours = [{"value": "Red", "price_modifier": 10}, {"value": "Blue"}]
		make_option(COLOUR, "Select", required=1, values=colours)
		make_option(ENGRAVING, "Text", label="Engraving", price_type="Percentage", price_modifier=10)
		make_option(DELIVERY, "Date")
		make_option(ARTWORK, "File", max_file_size_mb=1, allowed_file_types="pdf")
		doc = frappe.get_doc("Website Item", website_item_of(ITEM))
		doc.set("product_options", [{"option": name} for name in (COLOUR, ENGRAVING, DELIVERY, ARTWORK)])
		doc.save()

	def tearDown(self) -> None:
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def test_the_patch_adds_the_fields(self) -> None:
		self.assertTrue(frappe.get_meta("Website Item").has_field("product_options"))
		for doctype in ("Quotation Item", "Sales Order Item", "Sales Invoice Item"):
			self.assertTrue(frappe.get_meta(doctype).has_field(OPTIONS), doctype)

	def test_a_product_offers_its_options(self) -> None:
		shown = options.webshop_product_options(ITEM)
		self.assertEqual([o.name for o in shown], [COLOUR, ENGRAVING, DELIVERY, ARTWORK])
		self.assertEqual((shown[0].required, [v.value for v in shown[0].values]), (1, ["Red", "Blue"]))
		self.assertEqual((shown[1].label, shown[3].accept), ("Engraving", ".pdf"))
		with patch.object(options.frappe, "get_cached_value", return_value=ITEM):
			variant = options.offered_options("_Test Options Variant")
		self.assertEqual(len(variant), 4, "a variant: its template's")
		self.assertEqual(options.offered_options("_Test No Such Item"), [])

	def test_choices_are_checked(self) -> None:
		choices = options.choose(ITEM, {COLOUR: "Red", ENGRAVING: " Hi ", DELIVERY: "2026-12-24"})
		got = [(c["option"], c["value"], c["price_modifier"]) for c in choices]
		self.assertEqual(got, [(COLOUR, "Red", 10), (ENGRAVING, "Hi", 10), (DELIVERY, "2026-12-24", 0)])
		for chosen in (
			{ENGRAVING: "Hi"},
			{COLOUR: "Green"},
			{COLOUR: "Red", "_Test Unknown": "x"},
			{COLOUR: "Red", DELIVERY: "not a date"},
			{COLOUR: "Red", ENGRAVING: "x" * (options.TEXT_LIMIT + 1)},
		):
			with self.assertRaises(frappe.ValidationError, msg=str(chosen)):
				options.choose(ITEM, chosen)

	def test_files_are_the_customers_own_private_uploads(self) -> None:
		art = private_file()
		choices = options.choose(ITEM, {COLOUR: "Blue", ARTWORK: file_url(art)})
		self.assertEqual(choices[-1]["value"], file_url(art))
		with self.assertRaises(frappe.ValidationError):
			options.choose(ITEM, {COLOUR: "Blue", ARTWORK: "/private/files/someone-elses.pdf"})
		with self.assertRaises(frappe.ValidationError):
			options.choose(ITEM, {COLOUR: "Blue", ARTWORK: file_url(private_file("art.png", b"png"))})
		big = private_file("big.pdf", pdf(padding=1024 * 1024))
		with self.assertRaises(frappe.ValidationError):
			options.choose(ITEM, {COLOUR: "Blue", ARTWORK: file_url(big)})
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			options.choose(ITEM, {COLOUR: "Blue", ARTWORK: file_url(art)})

	def test_prices_and_description(self) -> None:
		self.assertEqual(options.unit_modifier([FLAT, PERCENT], 200), 30)
		described = options.describe("<p>Item</p>", [FLAT])
		expected = '<p>Item</p><div class="webshop-options"><br>Gift: Hi</div>'
		self.assertEqual(options.describe(described, [PERCENT]), expected)
		self.assertEqual(options.describe(described, []), "<p>Item</p>")
		file_choice: Choice = {
			"option": ARTWORK,
			"label": "Art",
			"type": "File",
			"value": "/private/files/a.pdf",
			"price_type": "Flat",
			"price_modifier": 0,
		}
		self.assertIn("Art: a.pdf", options.describe("", [file_choice]))
		self.assertEqual(options.line_choices(option_line("not json")), [])
		self.assertEqual(options.line_choices(option_line('{"a": 1}')), [])

	def test_the_line_is_priced_with_its_options_once(self) -> None:
		quotation = quotation_with([FLAT, PERCENT])
		row = lines_of(quotation)[0]
		priced = (row.price_list_rate, row.rate, row.get(OPTIONS_RATE), row.get(BASE_RATE))
		self.assertEqual(priced, (120, 120, 20, 100))
		self.assertIn("Colour: Red", row.description or "")
		quotation.save()
		self.assertEqual((lines_of(quotation)[0].rate, quotation.grand_total), (120, 240), "not added twice")
		quotation.submit()
		so = make_sales_order(str(quotation.name))
		so.delivery_date = add_days(nowdate(), 7)
		so.insert()
		self.assertEqual((lines_of(so)[0].rate, lines_of(so)[0].get(OPTIONS_RATE)), (120, 20))

	def test_a_rate_set_over_the_options_takes_them_again(self) -> None:
		quotation = quotation_with([FLAT])
		row = lines_of(quotation)[0]
		row.price_list_rate = 50
		priced: OptionsDocument = cast("OptionsDocument", quotation)
		self.assertTrue(options.price_lines(priced))
		self.assertEqual((row.price_list_rate, row.get(BASE_RATE)), (60, 50))
		self.assertFalse(options.price_lines(priced))
		options.validate(quotation)
		row.price_list_rate = 40
		options.validate(quotation)
		self.assertEqual((row.price_list_rate, row.rate), (50, 50), "options put back")

	def test_a_cart_line_needs_its_required_options(self) -> None:
		line = {"idx": 1, "item_code": ITEM, "item_name": ITEM}
		cart = frappe.get_doc({"doctype": "Quotation", "order_type": "Shopping Cart", "items": [line]})
		with self.assertRaises(frappe.ValidationError):
			options.validate(cart)

	def lines(self, cart: "Quotation") -> list[tuple[str, float, float]]:
		"""Each cart line's item, quantity and per-unit options price."""
		selling = cast("OptionsDocument", cart)
		return [(row.item_code, row.qty, row.webshop_options_rate or 0) for row in selling.items]

	def test_add_to_cart_with_options(self) -> None:
		art = private_file()
		cart = new_quotation(1)
		lines_of(cart)[0].price_list_rate = 100
		cart.insert()
		with in_cart(cart):
			with MultipleItems(1):
				chosen = json.dumps({COLOUR: "Red", ARTWORK: file_url(art)})
				self.assertEqual(options.add_to_cart_with_options(ITEM, 3, chosen), {"name": cart.name})
				self.assertEqual(self.lines(cart), [(ITEM, 1, 0), (ITEM, 3, 10)], "a line of its own")
				self.assertEqual(frappe.db.get_value("File", str(art.name), "attached_to_name"), cart.name)
				options.add_to_cart_with_options(ITEM, 2, chosen)
				self.assertEqual(self.lines(cart), [(ITEM, 1, 0), (ITEM, 5, 10)], "the same choices: added")
				options.add_to_cart_with_options(ITEM, 0, {COLOUR: "Blue"})
				self.assertEqual(len(lines_of(cart)), 3, "other choices: another line")
				self.assertEqual(lines_of(cart)[2].qty, 1)
			with self.assertRaises(frappe.ValidationError):
				options.add_to_cart_with_options(ITEM, 1, "[1]")
			cart.set("items", [])
			options.add_to_cart_with_options(ITEM, 1, {COLOUR: "Blue"})
			self.assertEqual(self.lines(cart), [(ITEM, 1, 0)], "the item's only line needs no setting")

	def test_a_second_configuration_needs_the_selling_setting(self) -> None:
		cart = new_quotation(1)
		lines_of(cart)[0].price_list_rate = 100
		lines_of(cart)[0].set(OPTIONS, json.dumps(options.choose(ITEM, {COLOUR: "Red"})))
		cart.insert()
		with in_cart(cart):
			with MultipleItems(0):
				options.add_to_cart_with_options(ITEM, 1, {COLOUR: "Red"})
				self.assertEqual(
					[row.qty for row in lines_of(cart)], [2], "the same configuration needs no setting"
				)
				with self.assertRaises(frappe.ValidationError) as refused:
					options.add_to_cart_with_options(ITEM, 1, {COLOUR: "Blue"})
		self.assertIn("Selling Settings", str(refused.exception), "the app's refusal, not ERPNext's")

	def test_a_line_with_options_is_not_upstreams(self) -> None:
		self.assertFalse(is_upstream_line(cast("Document", option_line(json.dumps([FLAT])))))
		for plain in (None, "", "[]"):
			row = frappe.get_doc({"doctype": "Quotation Item", OPTIONS: plain})
			self.assertTrue(is_upstream_line(row), repr(plain))

	def test_the_cart_row_changes_and_removes_its_line(self) -> None:
		cart = new_quotation(1)
		lines_of(cart)[0].price_list_rate = 100
		chosen = options.choose(ITEM, {COLOUR: "Red", ENGRAVING: "<b>Hi</b>"})
		lines_of(cart)[0].set(OPTIONS, json.dumps(chosen))
		cart.insert()
		line = str(lines_of(cart)[0].name)
		shown = options.webshop_line_choices(lines_of(cart)[0])
		shown_pairs = [(c.label, c.display) for c in shown]
		# Colour has no label of its own, so its name is shown; Engraving has one.
		self.assertEqual(shown_pairs, [(COLOUR, "Red"), ("Engraving", "<b>Hi</b>")])
		with in_cart(cart):
			self.assertEqual(options.update_option_line(line, 4), {"name": cart.name})
			self.assertEqual(lines_of(cart)[0].qty, 4)
			with self.assertRaises(frappe.ValidationError):
				options.update_option_line("_Test No Such Line", 1)
			self.assertEqual(options.update_option_line(line, 0), {"name": None})
		self.assertFalse(frappe.db.exists("Quotation", cart.name), "an emptied cart is deleted")

	def test_removing_one_line_keeps_the_others(self) -> None:
		cart = new_quotation(1)
		lines_of(cart)[0].price_list_rate = 100
		with MultipleItems(1):
			red = cart.append("items", {"item_code": ITEM, "qty": 1, "price_list_rate": 100})
			red.set(OPTIONS, json.dumps(options.choose(ITEM, {COLOUR: "Red"})))
			cart.insert()
			with in_cart(cart):
				options.update_option_line(str(lines_of(cart)[1].name), 0)
		self.assertEqual([row.get(OPTIONS) for row in lines_of(cart)], [None])
