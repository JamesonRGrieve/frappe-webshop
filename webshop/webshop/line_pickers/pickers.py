# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (line pickers, FDM 2026-12-15): a required choice another app puts on a cart line, such as the date of a
booking, without the webshop knowing the app.

An app registers ``webshop_line_pickers`` in its hooks: dotted paths, each ``fn(item_code) -> list[dict]`` (empty: no
choice for that item). Each dict is ``{"field", "label", "options": [{"value", "label", "disabled"}]}``; ``field``
is a field of the selling line (the app's own custom field, e.g. ``bk_occurrence``). A list, so one choice can follow
another (a seat after a date). The product page shows a required select per picker above Add to Cart
(``templates/includes/line_pickers.html``, Jinja ``webshop_line_pickers``; ``public/js/line_pickers.js`` posts the
picks with ``cart.update_cart(..., line_fields=)``).

``update_cart`` takes the picks as a JSON dict (``picked_values``): only fields some picker of the item declared, each
picker answered with one of its options that isn't disabled. A line matches on the item and those values
(``matches``), so two dates are two lines and qty 0 removes only that line. The cart shows each pick's option label
under the item (``webshop_line_picks``); the line's own field keeps the value. Whatever the app checks on the cart
Quotation's save (capacity, say) raises a ValidationError, which the cart shows as its error."""

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, NotRequired, Protocol, TypedDict, cast

import frappe
from frappe import _
from webshop.webshop.composites.fields import is_upstream_line

if TYPE_CHECKING:
	from collections.abc import Iterable

	from frappe.model.document import Document
	from webshop.webshop.product_options.fields import OptionLine

HOOK = "webshop_line_pickers"


class PickerOption(TypedDict):
	value: str
	label: str
	disabled: NotRequired[bool]


class Picker(TypedDict):
	field: str
	label: str
	options: list[PickerOption]


class Line(Protocol):
	"""A selling line, as a pick is read from it."""

	def get(self, key: str, /) -> object: ...


@dataclass(frozen=True)
class Pick:
	"""A line's pick, as the cart shows it."""

	label: str
	display: str


def webshop_line_pickers(item_code: str) -> list[Picker]:
	"""Jinja (the product page) and the cart: every registered picker's choices for ``item_code``, in hook order."""
	pickers: list[Picker] = []
	for path in frappe.get_hooks(HOOK):
		pickers.extend(cast("list[Picker]", frappe.get_attr(path)(item_code) or []))
	return pickers


def picked_values(item_code: str, line_fields: str | dict[str, object] | None, qty: float) -> dict[str, str]:
	"""The picks ``update_cart`` got for ``item_code``, by field. A field no picker of the item declared is refused;
	to add or change (``qty`` above 0) every picker needs an option of its own that isn't disabled. Removing (0)
	takes the values as they are, so a line whose option has gone can still be removed."""
	values = json.loads(line_fields) if isinstance(line_fields, str) else (line_fields or {})
	if not isinstance(values, dict):
		frappe.throw(_("The cart line's choices are not valid."))
	values = cast("dict[str, object]", values)
	pickers = {picker["field"]: picker for picker in webshop_line_pickers(item_code)}
	for field in values:
		if field not in pickers:
			frappe.throw(_("{0} is not a choice of {1}.").format(field, item_code))
	if qty <= 0:
		return {field: str(value) for field, value in values.items() if value}
	picks: dict[str, str] = {}
	for field, picker in pickers.items():
		value = str(values.get(field) or "")
		option = next((option for option in picker["options"] if option["value"] == value), None)
		if not value:
			frappe.throw(_("Choose {0}.").format(_(picker["label"])), title=_("Choose an Option"))
		if option is None or option.get("disabled"):
			frappe.throw(_("{0} isn't available for {1}.").format(_(picker["label"]), item_code))
		picks[field] = value
	return picks


def matches(row: Line, picks: dict[str, str]) -> bool:
	"""Whether the cart line holds these picks (no picks: any line)."""
	return all(str(row.get(field) or "") == value for field, value in picks.items())


def picked_lines(lines: "Iterable[Document]", picks: dict[str, str]) -> list["Document"]:
	"""Of an item's cart lines, upstream's that hold these picks (``update_cart`` sets the first one's qty)."""
	return [row for row in lines if is_upstream_line(row) and matches(row, picks)]


def kept_lines(lines: "Iterable[Document]", picks: dict[str, str]) -> list["Document"]:
	"""Of an item's cart lines, those ``update_cart`` keeps when it removes the item: composite and options lines,
	and with picks the lines holding other ones."""
	return [row for row in lines if not is_upstream_line(row) or not matches(row, picks)]


def refuse_second_pick(lines: "Iterable[Line]", item_code: str, picks: dict[str, str]) -> None:
	"""A new pick of an item already in the cart (a second date) is a second line of it, which ERPNext allows only
	with Selling Settings' ``allow_multiple_items``: refused here by name, as composites and options do."""
	if not picks or sum(1 for row in lines if row.get("item_code") == item_code) < 2:
		return
	# Uncached: the request's value cache keeps a single's value after the settings are saved.
	if frappe.db.get_single_value("Selling Settings", "allow_multiple_items", cache=False):
		return
	message = _(
		"{0} is already in the cart with another choice, and an item can be on more than one cart line "
		'only when "{1}" is turned on in Selling Settings.'
	)
	setting = _("Allow Item to Be Added Multiple Times in a Transaction")
	frappe.throw(message.format(frappe.bold(item_code), setting), title=_("Already in the Cart"))


def webshop_line_picks(row: "Document | OptionLine") -> list[Pick]:
	"""Jinja (the cart and order rows): the line's picks, each as its picker's label and the option's (the value
	itself when its option is gone)."""
	shown: list[Pick] = []
	for picker in webshop_line_pickers(str(row.get("item_code"))):
		value = row.get(picker["field"])
		if not value:
			continue
		labels = {option["value"]: option["label"] for option in picker["options"]}
		shown.append(Pick(label=_(picker["label"]), display=labels.get(str(value), str(value))))
	return shown


def webshop_line_fields(row: "Document | OptionLine") -> str:
	"""Jinja (the cart row): the line's picks as the JSON ``update_cart`` takes back, or "" for none."""
	fields = {
		picker["field"]: str(row.get(picker["field"]))
		for picker in webshop_line_pickers(str(row.get("item_code")))
		if row.get(picker["field"])
	}
	return json.dumps(fields, sort_keys=True) if fields else ""
