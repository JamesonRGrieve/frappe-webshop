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

import frappe
from frappe import _
from frappe.utils import flt, fmt_money
from webshop.webshop.composites.fields import CHOICES, COMPOSITE_ID, COMPOSITE_ITEM, UNIT_QTY
from webshop.webshop.shopping_cart import cart


def slots_of(web_item):
	"""``web_item``'s slots in order: slot → (required, its choice rows)."""
	slots = {}
	rows = frappe.get_all(
		"Webshop Composite Choice",
		filters={"parent": web_item, "parenttype": "Website Item", "parentfield": CHOICES},
		fields=["slot", "item_code", "qty", "required"],
		order_by="idx",
	)
	for row in rows:
		required, choices = slots.get(row.slot, (False, []))
		slots[row.slot] = (required or bool(row.required), [*choices, row])
	return slots


def composite_of(item_code):
	"""The composite Website Item whose own Item is ``item_code``, or None."""
	web_item = frappe.db.get_value("Website Item", {"item_code": item_code}, "name")
	return web_item if web_item and slots_of(web_item) else None


def webshop_composite_slots(item_code):
	"""Jinja (the product page): the composite's slots, each with its choices' names."""
	web_item = composite_of(item_code)
	if not web_item:
		return []
	return [
		frappe._dict(
			slot=slot,
			required=required,
			choices=[
				frappe._dict(
					item_code=row.item_code,
					item_name=frappe.get_cached_value("Item", row.item_code, "item_name"),
					qty=flt(row.qty) or 1,
				)
				for row in choices
			],
		)
		for slot, (required, choices) in slots_of(web_item).items()
	]


def pick(web_item, chosen):
	"""``chosen`` (slot → item code) checked against ``web_item``'s slots: the picked rows. A required slot left
	empty, an unknown slot or an item not among the slot's choices refuses."""
	slots = slots_of(web_item)
	unknown = set(chosen) - set(slots)
	if unknown:
		frappe.throw(_("{0} is not a part of this product.").format(", ".join(sorted(unknown))))
	picked = []
	for slot, (required, choices) in slots.items():
		item_code = chosen.get(slot)
		if not item_code:
			if required:
				frappe.throw(_("Choose {0}.").format(slot), title=_("Missing Part"))
			continue
		row = next((row for row in choices if row.item_code == item_code), None)
		if not row:
			frappe.throw(_("{0}: {1} is not one of its choices.").format(slot, item_code))
		picked.append(row)
	if not picked:
		frappe.throw(_("Choose the parts of this product."))
	return picked


@frappe.whitelist(methods=["POST"])
def add_composite_to_cart(item_code: str, choices: str | dict, qty: float = 1):
	"""The composite ``item_code``'s parts ``choices`` (slot → item code, JSON) put in the cart as one line each,
	``qty`` products' worth, tied together. Its cart's name."""
	web_item = composite_of(item_code)
	if not web_item:
		frappe.throw(_("{0} is not a composite product.").format(item_code))
	chosen = frappe.parse_json(choices) if isinstance(choices, str) else choices
	if not isinstance(chosen, dict):
		frappe.throw(_("Parts must be given by slot."))
	picked = pick(web_item, chosen)
	qty = flt(qty) or 1
	composite_id = frappe.generate_hash(length=12)
	quotation = cart._get_cart_quotation()
	for row in picked:
		unit_qty = flt(row.qty) or 1
		warehouse = frappe.get_cached_value("Website Item", {"item_code": row.item_code}, "website_warehouse")
		quotation.append(
			"items",
			{
				"item_code": row.item_code,
				"qty": qty * unit_qty,
				"warehouse": warehouse,
				COMPOSITE_ID: composite_id,
				COMPOSITE_ITEM: web_item,
				UNIT_QTY: unit_qty,
			},
		)
	save_cart(quotation)
	return {"name": quotation.name, "composite_id": composite_id}


@frappe.whitelist(methods=["POST"])
def update_composite(composite_id: str, qty: float):
	"""The cart's composite ``composite_id`` made ``qty`` products: each line its quantity per product times that;
	0 removes the composite."""
	quotation = cart._get_cart_quotation()
	lines = [row for row in quotation.items if row.get(COMPOSITE_ID) == composite_id]
	if not lines:
		frappe.throw(_("That product is no longer in the cart."))
	qty = flt(qty)
	if qty <= 0:
		quotation.set("items", [row for row in quotation.items if row.get(COMPOSITE_ID) != composite_id])
	else:
		for row in lines:
			row.qty = qty * (flt(row.get(UNIT_QTY)) or 1)
	if not quotation.items:
		with cart.system_permissions():
			quotation.delete()
		cart.set_cart_count(None)
		return {"name": None}
	save_cart(quotation)
	return {"name": quotation.name}


def save_cart(quotation):
	cart.apply_cart_settings(quotation=quotation)
	quotation.flags.ignore_permissions = True
	quotation.payment_schedule = []
	with cart.system_permissions():
		quotation.save()
	cart.set_cart_count(quotation)


def keep_groups_whole(doc, method=None):
	"""Quotation, Sales Order and Sales Invoice ``before_validate``: a draft that lost a line of a composite loses
	the rest of it."""
	before = doc.get_doc_before_save() if doc.docstatus == 0 and not doc.is_new() else None
	if not before:
		return
	counts = {}
	for row in before.get("items") or []:
		if row.get(COMPOSITE_ID):
			counts[row.get(COMPOSITE_ID)] = counts.get(row.get(COMPOSITE_ID), 0) + 1
	broken = set()
	for composite_id, count in counts.items():
		left = [row for row in doc.items if row.get(COMPOSITE_ID) == composite_id]
		if left and len(left) < count:
			broken.add(composite_id)
	if broken:
		doc.set("items", [row for row in doc.items if row.get(COMPOSITE_ID) not in broken])
		for idx, row in enumerate(doc.items, 1):
			row.idx = idx


def refuse_bare_composites(doc, method=None):
	"""Quotation ``validate``: a composite's own Item isn't sold in the cart; its parts are."""
	if doc.get("order_type") != "Shopping Cart":
		return
	for row in doc.items:
		if not row.get(COMPOSITE_ID) and composite_of(row.item_code):
			message = _("Row #{0}: choose the parts of {1} on its page.")
			frappe.throw(message.format(row.idx, frappe.bold(row.item_name)), title=_("Missing Part"))


def webshop_composite_group(doc, row):
	"""Jinja (cart, order page, print): for the first line of a composite in ``doc``, the composite as one row
	(name, its lines, products, amount); None for its other lines and for a line not of a composite."""
	composite_id = row.get(COMPOSITE_ID)
	if not composite_id:
		return None
	lines = [line for line in doc.items if line.get(COMPOSITE_ID) == composite_id]
	if lines[0] is not row:
		return None
	fields = ["web_item_name", "route"]
	web_item = frappe.db.get_value("Website Item", row.get(COMPOSITE_ITEM), fields, as_dict=True)
	web_item = web_item or frappe._dict()
	amount = sum(flt(line.amount) for line in lines)
	return frappe._dict(
		composite_id=composite_id,
		name=web_item.web_item_name or row.get(COMPOSITE_ITEM),
		route=web_item.route,
		lines=lines,
		qty=flt(lines[0].qty) / (flt(lines[0].get(UNIT_QTY)) or 1),
		amount=amount,
		formatted_amount=fmt_money(amount, currency=doc.get("currency")),
	)
