# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (composite products, issue #10): a product put together from parts, sold as one selling line per part.

A Website Item with Composite Choices (``composite_choices``: slot, item, quantity per product, required) is a
composite: its own Item isn't sold. On its page the customer picks one item per slot
(``templates/includes/composite.html``, posted by ``public/js/composites.js`` to ``add_composite_to_cart``); each
pick becomes its own cart line, priced as that item is (it must be a Website Item the store sells), with the shared
``webshop_composite_id``, the composite (``webshop_composite_item``) and its quantity per product
(``webshop_composite_unit_qty``). Stock, Delivery Notes and Pick Lists then handle the parts natively.

The lines of a composite stay together: ``update_composite`` sets the product's quantity on all of them (0 removes
them); a draft Quotation, Sales Order or Sales Invoice that loses one of them loses the rest (``keep_groups_whole``,
``before_validate``); upstream's cart, which finds lines by item code, leaves composite lines alone (marked lines in
``cart.update_cart``). The cart, the order page and the "Webshop Grouped" print formats show each composite as one
row under its name with the sum of its lines (``webshop_composite_group``)."""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

import frappe
from frappe import _
from frappe.utils.data import flt, fmt_money
from webshop.webshop.composites.fields import CHOICES, COMPOSITE_ID, COMPOSITE_ITEM, UNIT_QTY
from webshop.webshop.shopping_cart import cart

if TYPE_CHECKING:
	from erpnext.selling.doctype.quotation.quotation import Quotation
	from frappe.model.document import Document
	from webshop.webshop.composites.fields import CompositeDocument, CompositeLine


@dataclass(frozen=True)
class Part:
	"""One of a slot's choices: an item and its quantity per product."""

	item_code: str
	qty: float


@dataclass(frozen=True)
class ShownChoice:
	"""A slot's choice, as the product page shows it."""

	item_code: str
	item_name: str
	qty: float


@dataclass(frozen=True)
class ShownSlot:
	"""A slot, as the product page shows it."""

	slot: str
	required: bool
	choices: list[ShownChoice]


@dataclass(frozen=True)
class Group:
	"""A composite in a document, shown as one row."""

	composite_id: str
	name: str
	route: str | None
	lines: list["CompositeLine"]
	qty: float
	amount: float
	formatted_amount: str


type Slots = dict[str, tuple[bool, list[Part]]]


def slots_of(web_item: str) -> Slots:
	"""``web_item``'s slots in order: slot → (required, its choices)."""
	slots: Slots = {}
	rows = frappe.get_all(
		"Webshop Composite Choice",
		filters={"parent": web_item, "parenttype": "Website Item", "parentfield": CHOICES},
		fields=["slot", "item_code", "qty", "required"],
		order_by="idx",
	)
	for row in rows:
		slot = str(row["slot"])
		required, choices = slots.get(slot, (False, []))
		part = Part(item_code=str(row["item_code"]), qty=flt(cast("float | None", row["qty"])) or 1)
		slots[slot] = (required or bool(row["required"]), [*choices, part])
	return slots


def composite_of(item_code: str) -> str | None:
	"""The composite Website Item whose own Item is ``item_code``, or None."""
	web_item = frappe.db.get_value("Website Item", {"item_code": item_code}, "name")
	return str(web_item) if web_item and slots_of(str(web_item)) else None


def webshop_composite_slots(item_code: str) -> list[ShownSlot]:
	"""Jinja (the product page): the composite's slots, each with its choices' names."""
	web_item = composite_of(item_code)
	if not web_item:
		return []
	return [
		ShownSlot(
			slot=slot,
			required=required,
			choices=[
				ShownChoice(
					item_code=part.item_code,
					item_name=str(frappe.get_cached_value("Item", part.item_code, "item_name")),
					qty=part.qty,
				)
				for part in choices
			],
		)
		for slot, (required, choices) in slots_of(web_item).items()
	]


def pick(web_item: str, chosen: Mapping[str, object]) -> list[Part]:
	"""``chosen`` (slot → item code) checked against ``web_item``'s slots: the picked parts. A required slot left
	empty, an unknown slot or an item not among the slot's choices refuses."""
	slots = slots_of(web_item)
	unknown = set(chosen) - set(slots)
	if unknown:
		frappe.throw(_("{0} is not a part of this product.").format(", ".join(sorted(unknown))))
	picked: list[Part] = []
	for slot, (required, choices) in slots.items():
		item_code = chosen.get(slot)
		if not item_code:
			if required:
				frappe.throw(_("Choose {0}.").format(slot), title=_("Missing Part"))
			continue
		part = next((part for part in choices if part.item_code == item_code), None)
		if not part:
			frappe.throw(_("{0}: {1} is not one of its choices.").format(slot, item_code))
		picked.append(part)
	if not picked:
		frappe.throw(_("Choose the parts of this product."))
	return picked


@frappe.whitelist(methods=["POST"])
def add_composite_to_cart(item_code: str, choices: str | dict[str, str], qty: float = 1) -> dict[str, str]:
	"""The composite ``item_code``'s parts ``choices`` (slot → item code, JSON) put in the cart as one line each,
	``qty`` products' worth, tied together. Its cart's name."""
	web_item = composite_of(item_code)
	if not web_item:
		frappe.throw(_("{0} is not a composite product.").format(item_code))
	chosen: object = json.loads(choices) if isinstance(choices, str) else choices
	if not isinstance(chosen, dict):
		frappe.throw(_("Parts must be given by slot."))
	picked = pick(web_item, cast("dict[str, object]", chosen))
	products = flt(qty) or 1
	composite_id = frappe.generate_hash(length=12)
	quotation = cast("Quotation", cart._get_cart_quotation())
	for part in picked:
		warehouse = frappe.get_cached_value(
			"Website Item", {"item_code": part.item_code}, "website_warehouse"
		)
		quotation.append(
			"items",
			{
				"item_code": part.item_code,
				"qty": products * part.qty,
				"warehouse": warehouse,
				COMPOSITE_ID: composite_id,
				COMPOSITE_ITEM: web_item,
				UNIT_QTY: part.qty,
			},
		)
	refuse_repeated_items(cast("CompositeDocument", quotation), item_code)
	save_cart(quotation)
	return {"name": str(quotation.name), "composite_id": composite_id}


def refuse_repeated_items(selling: CompositeDocument, item_code: str) -> None:
	"""A part already in the cart (on its own or in another composite) is the same item on a second line, which
	ERPNext allows only with Selling Settings' ``allow_multiple_items``: refused here by name, not by ERPNext's
	generic duplicate-row error. By item alone: a new line's warehouse is only filled in by ERPNext's validate."""
	items = [row.item_code for row in selling.items]
	if len(items) == len(set(items)):
		return
	# Uncached: the request's value cache keeps a single's value after the settings are saved.
	if frappe.db.get_single_value("Selling Settings", "allow_multiple_items", cache=False):
		return
	message = _(
		"{0}: a part of it is already in the cart, and an item can be on more than one cart line only when "
		'"{1}" is turned on in Selling Settings.'
	)
	setting = _("Allow Item to Be Added Multiple Times in a Transaction")
	frappe.throw(message.format(frappe.bold(item_code), setting), title=_("Part Already in the Cart"))


@frappe.whitelist(methods=["POST"])
def update_composite(composite_id: str, qty: float) -> dict[str, str | None]:
	"""The cart's composite ``composite_id`` made ``qty`` products: each line its quantity per product times that;
	0 removes the composite."""
	quotation = cast("Quotation", cart._get_cart_quotation())
	selling: CompositeDocument = cast("CompositeDocument", quotation)
	lines = [row for row in selling.items if row.webshop_composite_id == composite_id]
	if not lines:
		frappe.throw(_("That product is no longer in the cart."))
	products = flt(qty)
	if products <= 0:
		selling.set("items", [row for row in selling.items if row.webshop_composite_id != composite_id])
	else:
		for row in lines:
			row.qty = products * (flt(row.webshop_composite_unit_qty) or 1)
	if not selling.items:
		with cart.system_permissions():
			quotation.delete()
		cart.set_cart_count(None)
		return {"name": None}
	save_cart(quotation)
	return {"name": str(quotation.name)}


def save_cart(quotation: "Quotation") -> None:
	cart.apply_cart_settings(quotation=quotation)
	quotation.flags.ignore_permissions = True
	quotation.payment_schedule = []
	with cart.system_permissions():
		quotation.save()
	cart.set_cart_count(quotation)


def keep_groups_whole(doc: "Document", _method: str | None = None) -> None:
	"""Quotation, Sales Order and Sales Invoice ``before_validate``: a draft that lost a line of a composite loses
	the rest of it."""
	selling = cast("CompositeDocument", doc)
	before = selling.get_doc_before_save() if selling.docstatus == 0 and not selling.is_new() else None
	if not before:
		return
	counts: dict[str, int] = {}
	for row in before.items:
		if row.webshop_composite_id:
			counts[row.webshop_composite_id] = counts.get(row.webshop_composite_id, 0) + 1
	broken: set[str] = set()
	for composite_id, count in counts.items():
		left = [row for row in selling.items if row.webshop_composite_id == composite_id]
		if left and len(left) < count:
			broken.add(composite_id)
	if broken:
		selling.set("items", [row for row in selling.items if row.webshop_composite_id not in broken])
		for idx, row in enumerate(selling.items, 1):
			row.idx = idx


def refuse_bare_composites(doc: "Document", _method: str | None = None) -> None:
	"""Quotation ``validate``: a composite's own Item isn't sold in the cart; its parts are."""
	selling = cast("CompositeDocument", doc)
	if selling.get("order_type") != "Shopping Cart":
		return
	for row in selling.items:
		if not row.webshop_composite_id and composite_of(row.item_code):
			message = _("Row #{0}: choose the parts of {1} on its page.")
			frappe.throw(message.format(row.idx, frappe.bold(row.item_name)), title=_("Missing Part"))


def webshop_composite_group(doc: "CompositeDocument", row: "CompositeLine") -> Group | None:
	"""Jinja (cart, order page, print): for the first line of a composite in ``doc``, the composite as one row
	(name, its lines, products, amount); None for its other lines and for a line not of a composite."""
	composite_id = row.webshop_composite_id
	if not composite_id:
		return None
	lines = [line for line in doc.items if line.webshop_composite_id == composite_id]
	if lines[0] is not row:
		return None
	found = frappe.db.get_value(
		"Website Item", row.webshop_composite_item, ["web_item_name", "route"], as_dict=True
	)
	amount = sum(flt(line.amount) for line in lines)
	return Group(
		composite_id=composite_id,
		name=str((found and found["web_item_name"]) or row.webshop_composite_item),
		route=cast("str | None", found["route"]) if found else None,
		lines=lines,
		qty=flt(lines[0].qty) / (flt(lines[0].webshop_composite_unit_qty) or 1),
		amount=amount,
		formatted_amount=fmt_money(amount, currency=doc.currency or None),
	)
