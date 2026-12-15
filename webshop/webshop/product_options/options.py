# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (product options, issue #9): the options a product offers, the customer's choice of them, and their price
on the selling line.

A Website Item lists its options (``product_options``; a variant without its own Website Item takes its template's).
On the product page the customer fills them in (``templates/includes/product_options.html``, posted by
``public/js/product_options.js`` to ``add_to_cart_with_options``): a choice must be one of the option's, a date a
date, a text at most ``TEXT_LIMIT`` characters, a file one the logged-in customer uploaded as private, within the
option's size and of an allowed type (it is attached to the cart). The cart holds one line per configuration: adding
the same choices again adds to that line's quantity, other choices make a line of their own. Such a line isn't
upstream's (``is_upstream_line``: upstream's cart finds lines by item code), so the cart shows it on its own row
(``templates/includes/cart/options_row.html``), changed or removed by ``update_option_line``. A second line of one
item needs Selling Settings' ``allow_multiple_items`` (ERPNext's rule); without it the add is refused by name.

The line keeps the choices with their prices as JSON (``webshop_options``), so the price stays what was chosen.
Their per-unit price (``webshop_options_rate``: flat amounts, and percentages of the line's price list rate before
options) is added to the line's Price List Rate before ERPNext prices the line, on every save of Quotation, Sales
Order and Sales Invoice (``price_lines``; ``webshop_options_base_rate`` keeps the rate before options, so a save
doesn't add them twice), and the description lists them. Discounts then apply to the whole. A line with options is
priced from its price list rate: a rate typed over it is recalculated."""

import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, TypedDict, cast

import frappe
from frappe import _
from frappe.utils.data import cint, cstr, escape_html, flt, getdate
from webshop.webshop.composites.fields import COMPOSITE_ID
from webshop.webshop.line_pickers.pickers import matches, picked_values
from webshop.webshop.product_options.fields import PRODUCT_OPTIONS
from webshop.webshop.shopping_cart import cart

if TYPE_CHECKING:
	from erpnext.selling.doctype.quotation.quotation import Quotation
	from frappe.model.document import Document
	from webshop.webshop.doctype.webshop_product_option.webshop_product_option import WebshopProductOption
	from webshop.webshop.product_options.fields import OptionLine, OptionsDocument

OPTION = "Webshop Product Option"
TEXT_LIMIT = 500
DESCRIPTION_BLOCK = re.compile(r'<div class="webshop-options">.*?</div>', re.DOTALL)


class Choice(TypedDict):
	"""An option the customer chose, as a line keeps it (``webshop_options``)."""

	option: str
	label: str
	type: str
	value: str
	price_type: str
	price_modifier: float


@dataclass(frozen=True)
class ShownValue:
	"""A Select option's choice, as the product page shows it."""

	value: str
	price_modifier: float


@dataclass(frozen=True)
class ShownOption:
	"""An option, as the product page's form shows it."""

	name: str
	label: str
	type: str
	required: int
	price_type: str
	price_modifier: float
	values: list[ShownValue]
	accept: str
	description: str | None


@dataclass(frozen=True)
class ShownChoice:
	"""A line's chosen option, as the cart row shows it."""

	label: str
	display: str


def website_item_of(item_code: str) -> str | None:
	"""The Website Item selling ``item_code``, or its template's."""
	name = frappe.db.get_value("Website Item", {"item_code": item_code}, "name")
	if not name:
		template = frappe.get_cached_value("Item", item_code, "variant_of")
		name = template and frappe.db.get_value("Website Item", {"item_code": template}, "name")
	return str(name) if name else None


def offered_options(item_code: str) -> list["WebshopProductOption"]:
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
	return [cast("WebshopProductOption", frappe.get_cached_doc(OPTION, str(name))) for name in names]


def webshop_product_options(item_code: str) -> list[ShownOption]:
	"""Jinja (the product page): ``item_code``'s options as the form shows them."""
	return [shown(option) for option in offered_options(item_code)]


def shown(option: WebshopProductOption) -> ShownOption:
	return ShownOption(
		name=str(option.name),
		label=option.label or option.option_name,
		type=option.option_type,
		required=cint(option.required),
		price_type=option.price_type,
		price_modifier=flt(option.price_modifier),
		values=[ShownValue(value=row.value, price_modifier=flt(row.price_modifier)) for row in option.values],
		accept=",".join(f".{ext}" for ext in allowed_types(option)),
		description=option.description,
	)


def allowed_types(option: WebshopProductOption) -> list[str]:
	return [ext.strip().lower().lstrip(".") for ext in cstr(option.allowed_file_types).split() if ext.strip()]


def choose(item_code: str, chosen: Mapping[str, object]) -> list[Choice]:
	"""``chosen`` (option name → value) checked against ``item_code``'s options: the choices, each with its label,
	type, value and price. A required option left empty, or a value not of the option, refuses."""
	options = {str(option.name): option for option in offered_options(item_code)}
	unknown = set(chosen) - set(options)
	if unknown:
		frappe.throw(_("{0} is not an option of this product.").format(", ".join(sorted(unknown))))
	choices: list[Choice] = []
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


def check_value(option: WebshopProductOption, value: str, label: str) -> float:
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


def check_file(option: WebshopProductOption, file_url: str, label: str) -> None:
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
	if limit and flt(cast("int | None", found[0]["file_size"])) > limit:
		frappe.throw(_("{0}: the file is larger than {1} MB.").format(label, flt(option.max_file_size_mb)))
	extension = os.path.splitext(cstr(found[0]["file_name"]))[1].lower().lstrip(".")
	allowed = allowed_types(option)
	if allowed and extension not in allowed:
		frappe.throw(_("{0}: only {1} files.").format(label, ", ".join(allowed)))


def unit_modifier(choices: list[Choice], base: float) -> float:
	"""The per-unit price of ``choices`` on a price list rate of ``base``."""
	total = 0.0
	for choice in choices:
		modifier = flt(choice.get("price_modifier"))
		total += modifier * flt(base) / 100 if choice.get("price_type") == "Percentage" else modifier
	return total


def describe(description: str | None, choices: list[Choice]) -> str:
	"""``description`` with its options block (re)written to list ``choices``."""
	rows = "".join(f"<br>{escape_html(c['label'])}: {escape_html(display(c))}" for c in choices)
	base = DESCRIPTION_BLOCK.sub("", cstr(description))
	return f'{base}<div class="webshop-options">{rows}</div>' if rows else base


def display(choice: Choice) -> str:
	if choice.get("type") == "File":
		return os.path.basename(cstr(choice.get("value")))
	return cstr(choice.get("value"))


def webshop_line_choices(row: "OptionLine") -> list[ShownChoice]:
	"""Jinja (the cart row): the line's chosen options, each as its label and the value shown."""
	return [ShownChoice(label=choice["label"], display=display(choice)) for choice in line_choices(row)]


def line_choices(row: "OptionLine") -> list[Choice]:
	try:
		choices: object = json.loads(row.webshop_options or "[]")
	except ValueError:
		return []
	return cast("list[Choice]", choices) if isinstance(choices, list) else []


def price_lines(doc: OptionsDocument) -> bool:
	"""Adds each line's options to its Price List Rate (once: the rate before them is kept) and lists them in its
	description. Whether a rate changed."""
	changed = False
	for row in doc.items:
		choices = line_choices(row)
		if not choices:
			continue
		precision = row.precision("price_list_rate")
		applied = flt(flt(row.webshop_options_base_rate) + flt(row.webshop_options_rate), precision)
		priced = row.webshop_options_base_rate is not None and flt(row.price_list_rate, precision) == applied
		base = flt(row.webshop_options_base_rate) if priced else flt(row.price_list_rate)
		modifier = flt(unit_modifier(choices, base), precision)
		row.description = describe(row.description, choices)
		if priced and modifier == flt(row.webshop_options_rate, precision):
			continue
		row.webshop_options_base_rate = base
		row.webshop_options_rate = modifier
		row.price_list_rate = flt(base + modifier, precision)
		row.rate = 0
		changed = True
	return changed


def before_validate(doc: "Document", _method: str | None = None) -> None:
	"""Quotation, Sales Order and Sales Invoice ``before_validate``: options priced before ERPNext prices the lines."""
	price_lines(cast("OptionsDocument", doc))


def validate(doc: "Document", _method: str | None = None) -> None:
	"""Quotation, Sales Order and Sales Invoice ``validate``: a pricing rule that set a line's price list rate took
	its options off; put back, and the totals recalculated. A cart line of an item with a required option needs it."""
	selling = cast("OptionsDocument", doc)
	if selling.doctype == "Quotation" and selling.get("order_type") == "Shopping Cart":
		for row in selling.items:
			if not line_choices(row) and any(option.required for option in offered_options(row.item_code)):
				message = _("Row #{0}: choose the options of {1} on its page.")
				frappe.throw(message.format(row.idx, frappe.bold(row.item_name)), title=_("Missing Option"))
	if price_lines(selling):
		selling.calculate_taxes_and_totals()


@frappe.whitelist(methods=["POST"])
def add_to_cart_with_options(
	item_code: str,
	qty: float = 1,
	options: str | dict[str, str] | None = None,
	line_fields: str | dict[str, object] | None = None,
) -> dict[str, str]:
	"""The product page's add-to-cart with options: ``item_code`` with its options ``options`` (option → value,
	JSON) checked and priced, and the line pickers' picks ``line_fields`` (``line_pickers.pickers``). The same
	choices and picks again add ``qty`` to their line; others get a line of their own. Its cart's name."""
	picks = picked_values(item_code, line_fields, flt(qty) or 1)
	chosen: object = json.loads(options) if isinstance(options, str) else options or {}
	if not isinstance(chosen, dict):
		frappe.throw(_("Options must be given by option name."))
	choices = choose(item_code, cast("dict[str, object]", chosen))
	quotation = cast("Quotation", cart._get_cart_quotation())
	row = same_configuration(cast("OptionsDocument", quotation), item_code, choices, picks)
	if row:
		row.qty = flt(row.qty) + (flt(qty) or 1)
	else:
		warehouse = frappe.get_cached_value("Website Item", {"item_code": item_code}, "website_warehouse")
		fields = {"item_code": item_code, "warehouse": warehouse, "qty": flt(qty) or 1, **picks}
		row = cast("OptionLine", quotation.append("items", fields))
		row.webshop_options = json.dumps(choices) if choices else None
		refuse_repeated_item(cast("OptionsDocument", quotation), item_code)
	save_cart(quotation)
	for choice in choices:
		if choice["type"] == "File":
			attach(choice["value"], str(quotation.name))
	return {"name": str(quotation.name)}


def same_configuration(
	doc: OptionsDocument, item_code: str, choices: list[Choice], picks: dict[str, str] | None = None
) -> OptionLine | None:
	"""``doc``'s line of ``item_code`` with exactly ``choices`` (none: a plain line) and holding ``picks``, not part
	of a composite."""
	for row in doc.items:
		if row.item_code != item_code or row.get(COMPOSITE_ID) or line_choices(row) != choices:
			continue
		if matches(row, picks or {}):
			return row
	return None


def refuse_repeated_item(doc: OptionsDocument, item_code: str) -> None:
	"""A new configuration of an item already in the cart is a second line of it, which ERPNext allows only with
	Selling Settings' ``allow_multiple_items``: refused here by name, not by ERPNext's generic duplicate-row error."""
	if sum(1 for row in doc.items if row.item_code == item_code) < 2:
		return
	# Uncached: the request's value cache keeps a single's value after the settings are saved.
	if frappe.db.get_single_value("Selling Settings", "allow_multiple_items", cache=False):
		return
	message = _(
		"{0} is already in the cart with other options, and an item can be on more than one cart line only when "
		'"{1}" is turned on in Selling Settings.'
	)
	setting = _("Allow Item to Be Added Multiple Times in a Transaction")
	frappe.throw(message.format(frappe.bold(item_code), setting), title=_("Already in the Cart"))


@frappe.whitelist(methods=["POST"])
def update_option_line(line: str, qty: float) -> dict[str, str | None]:
	"""The cart line ``line`` (one with options) made ``qty``; 0 removes it. Its cart's name, None once empty."""
	quotation = cast("Quotation", cart._get_cart_quotation())
	selling = cast("OptionsDocument", quotation)
	row = next((row for row in selling.items if row.name == line and line_choices(row)), None)
	if not row:
		frappe.throw(_("That item is no longer in the cart."))
	if flt(qty) <= 0:
		quotation.set("items", [other for other in selling.items if other.name != line])
	else:
		row.qty = flt(qty)
	if not quotation.items:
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


def attach(file_url: str, quotation: str) -> None:
	"""The customer's uploaded file goes with the cart, so the shop can open it from the order."""
	uploads = {"file_url": file_url, "owner": frappe.session.user}
	for name in frappe.get_all("File", filters=uploads, pluck="name"):
		frappe.db.set_value("File", name, {"attached_to_doctype": "Quotation", "attached_to_name": quotation})
