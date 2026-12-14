# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (product options, issue #9): the options a product offers, the customer's choice of them, and their price
on the selling line.

A Website Item lists its options (``product_options``; a variant without its own Website Item takes its template's).
On the product page the customer fills them in (``templates/includes/product_options.html``, posted by
``public/js/product_options.js`` to ``add_to_cart_with_options``): a choice must be one of the option's, a date a
date, a text at most ``TEXT_LIMIT`` characters, a file one the logged-in customer uploaded as private, within the
option's size and of an allowed type (it is attached to the cart). The cart holds one configuration per item, as
upstream's cart holds one line per item: adding again replaces it.

The line keeps the choices with their prices as JSON (``webshop_options``), so the price stays what was chosen.
Their per-unit price (``webshop_options_rate``: flat amounts, and percentages of the line's price list rate before
options) is added to the line's Price List Rate before ERPNext prices the line, on every save of Quotation, Sales
Order and Sales Invoice (``price_lines``; ``webshop_options_base_rate`` keeps the rate before options, so a save
doesn't add them twice), and the description lists them. Discounts then apply to the whole. A line with options is
priced from its price list rate: a rate typed over it is recalculated."""

import json
import os
import re

import frappe
from frappe import _
from frappe.utils import cint, cstr, escape_html, flt, getdate
from webshop.webshop.composites.fields import is_upstream_line
from webshop.webshop.product_options.fields import BASE_RATE, OPTIONS, OPTIONS_RATE, PRODUCT_OPTIONS
from webshop.webshop.shopping_cart import cart

OPTION = "Webshop Product Option"
TEXT_LIMIT = 500
DESCRIPTION_BLOCK = re.compile(r'<div class="webshop-options">.*?</div>', re.DOTALL)


def website_item_of(item_code):
	"""The Website Item selling ``item_code``, or its template's."""
	name = frappe.db.get_value("Website Item", {"item_code": item_code}, "name")
	if not name:
		template = frappe.get_cached_value("Item", item_code, "variant_of")
		name = template and frappe.db.get_value("Website Item", {"item_code": template}, "name")
	return name


def offered_options(item_code):
	"""The Webshop Product Options ``item_code``'s Website Item offers, in its order."""
	web_item = website_item_of(item_code)
	if not web_item:
		return []
	names = frappe.get_all(
		"Website Item Product Option",
		filters={"parent": web_item, "parenttype": "Website Item", "parentfield": PRODUCT_OPTIONS},
		order_by="idx",
		pluck="option",
	)
	return [frappe.get_cached_doc(OPTION, name) for name in names]


def webshop_product_options(item_code):
	"""Jinja (the product page): ``item_code``'s options as the form shows them."""
	return [shown(option) for option in offered_options(item_code)]


def shown(option):
	values = [frappe._dict(value=row.value, price_modifier=flt(row.price_modifier)) for row in option.values]
	return frappe._dict(
		name=option.name,
		label=option.label or option.option_name,
		type=option.option_type,
		required=cint(option.required),
		price_type=option.price_type,
		price_modifier=flt(option.price_modifier),
		values=values,
		accept=",".join(f".{ext}" for ext in allowed_types(option)),
		description=option.description,
	)


def allowed_types(option):
	return [ext.strip().lower().lstrip(".") for ext in cstr(option.allowed_file_types).split() if ext.strip()]


def choose(item_code, chosen):
	"""``chosen`` (option name → value) checked against ``item_code``'s options: the choices, each with its label,
	type, value and price. A required option left empty, or a value not of the option, refuses."""
	options = {option.name: option for option in offered_options(item_code)}
	unknown = set(chosen) - set(options)
	if unknown:
		frappe.throw(_("{0} is not an option of this product.").format(", ".join(sorted(unknown))))
	choices = []
	for name, option in options.items():
		value = cstr(chosen.get(name)).strip()
		label = option.label or option.option_name
		if not value:
			if option.required:
				frappe.throw(_("Choose {0}.").format(label), title=_("Missing Option"))
			continue
		modifier = check_value(option, value, label)
		choices.append(
			{
				"option": name,
				"label": label,
				"type": option.option_type,
				"value": value,
				"price_type": option.price_type,
				"price_modifier": modifier,
			}
		)
	return choices


def check_value(option, value, label):
	"""Refuses ``value`` when it isn't one of ``option``'s; its price modifier."""
	if option.option_type == "Select":
		match = next((row for row in option.values if row.value == value), None)
		if not match:
			frappe.throw(_("{0}: {1} is not one of the choices.").format(label, value))
		return flt(match.price_modifier)
	if option.option_type == "Date":
		try:
			getdate(value)
		except Exception:
			frappe.throw(_("{0}: {1} is not a date.").format(label, value))
	elif option.option_type == "Text" and len(value) > TEXT_LIMIT:
		frappe.throw(_("{0}: at most {1} characters.").format(label, TEXT_LIMIT))
	elif option.option_type == "File":
		check_file(option, value, label)
	return flt(option.price_modifier)


def check_file(option, file_url, label):
	"""``file_url`` is a private file the logged-in customer uploaded, within ``option``'s size and types."""
	if frappe.session.user == "Guest":
		frappe.throw(_("Log in to upload a file."), frappe.PermissionError)
	found = frappe.get_all(
		"File",
		filters={"file_url": file_url, "is_private": 1, "owner": frappe.session.user},
		fields=["name", "file_name", "file_size"],
		limit=1,
	)
	if not found:
		frappe.throw(_("{0}: upload the file again.").format(label))
	limit = flt(option.max_file_size_mb) * 1024 * 1024
	if limit and flt(found[0].file_size) > limit:
		frappe.throw(_("{0}: the file is larger than {1} MB.").format(label, flt(option.max_file_size_mb)))
	extension = os.path.splitext(cstr(found[0].file_name))[1].lower().lstrip(".")
	allowed = allowed_types(option)
	if allowed and extension not in allowed:
		frappe.throw(_("{0}: only {1} files.").format(label, ", ".join(allowed)))


def unit_modifier(choices, base):
	"""The per-unit price of ``choices`` on a price list rate of ``base``."""
	total = 0.0
	for choice in choices:
		modifier = flt(choice.get("price_modifier"))
		total += modifier * flt(base) / 100 if choice.get("price_type") == "Percentage" else modifier
	return total


def describe(description, choices):
	"""``description`` with its options block (re)written to list ``choices``."""
	rows = "".join(f"<br>{escape_html(c['label'])}: {escape_html(display(c))}" for c in choices)
	base = DESCRIPTION_BLOCK.sub("", cstr(description))
	return f'{base}<div class="webshop-options">{rows}</div>' if rows else base


def display(choice):
	if choice.get("type") == "File":
		return os.path.basename(cstr(choice.get("value")))
	return cstr(choice.get("value"))


def line_choices(row):
	try:
		choices = json.loads(row.get(OPTIONS) or "[]")
	except ValueError:
		return []
	return choices if isinstance(choices, list) else []


def price_lines(doc):
	"""Adds each line's options to its Price List Rate (once: the rate before them is kept) and lists them in its
	description. Whether a rate changed."""
	changed = False
	for row in doc.get("items") or []:
		choices = line_choices(row)
		if not choices:
			continue
		precision = row.precision("price_list_rate")
		applied = flt(flt(row.get(BASE_RATE)) + flt(row.get(OPTIONS_RATE)), precision)
		priced = row.get(BASE_RATE) is not None and flt(row.price_list_rate, precision) == applied
		base = flt(row.get(BASE_RATE)) if priced else flt(row.price_list_rate)
		modifier = flt(unit_modifier(choices, base), precision)
		row.description = describe(row.description, choices)
		if priced and modifier == flt(row.get(OPTIONS_RATE), precision):
			continue
		row.set(BASE_RATE, base)
		row.set(OPTIONS_RATE, modifier)
		row.price_list_rate = flt(base + modifier, precision)
		row.rate = 0
		changed = True
	return changed


def before_validate(doc, method=None):
	"""Quotation, Sales Order and Sales Invoice ``before_validate``: options priced before ERPNext prices the lines."""
	price_lines(doc)


def validate(doc, method=None):
	"""Quotation, Sales Order and Sales Invoice ``validate``: a pricing rule that set a line's price list rate took
	its options off; put back, and the totals recalculated. A cart line of an item with a required option needs it."""
	if doc.doctype == "Quotation" and doc.get("order_type") == "Shopping Cart":
		for row in doc.items:
			if not line_choices(row) and any(option.required for option in offered_options(row.item_code)):
				message = _("Row #{0}: choose the options of {1} on its page.")
				frappe.throw(message.format(row.idx, frappe.bold(row.item_name)), title=_("Missing Option"))
	if price_lines(doc):
		doc.calculate_taxes_and_totals()


@frappe.whitelist(methods=["POST"])
def add_to_cart_with_options(item_code: str, qty: float = 1, options: str | dict | None = None):
	"""The product page's add-to-cart with options: ``item_code``'s cart line, its options ``options`` (option →
	value, JSON) checked and priced. The cart holds one line per item, so this replaces an earlier choice."""
	chosen = frappe.parse_json(options) if options else {}
	if not isinstance(chosen, dict):
		frappe.throw(_("Options must be given by option name."))
	choices = choose(item_code, chosen)
	quotation = cart._get_cart_quotation()
	rows = [row for row in quotation.get("items", {"item_code": item_code}) if is_upstream_line(row)]
	if rows:
		row = rows[0]
	else:
		warehouse = frappe.get_cached_value("Website Item", {"item_code": item_code}, "website_warehouse")
		row = quotation.append("items", {"item_code": item_code, "warehouse": warehouse})
	row.qty = flt(qty) or 1
	row.set(OPTIONS, json.dumps(choices))
	cart.apply_cart_settings(quotation=quotation)
	quotation.flags.ignore_permissions = True
	quotation.payment_schedule = []
	with cart.system_permissions():
		quotation.save()
	cart.set_cart_count(quotation)
	for choice in choices:
		if choice["type"] == "File":
			attach(choice["value"], quotation.name)
	return {"name": quotation.name}


def attach(file_url, quotation):
	"""The customer's uploaded file goes with the cart, so the shop can open it from the order."""
	uploads = {"file_url": file_url, "owner": frappe.session.user}
	for name in frappe.get_all("File", filters=uploads, pluck="name"):
		frappe.db.set_value("File", name, {"attached_to_doctype": "Quotation", "attached_to_name": quotation})
