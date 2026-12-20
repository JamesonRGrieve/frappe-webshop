# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (composite products, issue #10): Website Item's composite choices and the selling lines' composite group,
created on install and by the ``add_composites`` patch (idempotent: ``create_custom_fields`` updates them).

``CompositeLine`` and ``CompositeDocument`` are a selling line and its document as the composites read and write
them; they exist for the type checker only."""

from typing import TYPE_CHECKING

from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from webshop.webshop.product_options.fields import OPTIONS

if TYPE_CHECKING:
	from typing import Protocol

	from frappe.model.document import Document

	class CompositeLine(Protocol):
		"""A Quotation, Sales Order or Sales Invoice line, perhaps a part of a composite."""

		item_code: str
		item_name: str
		idx: int
		qty: float
		amount: float
		webshop_composite_id: str | None
		webshop_composite_item: str | None
		webshop_composite_unit_qty: float

	class CompositeDocument(Protocol):
		"""A Quotation, Sales Order or Sales Invoice."""

		doctype: str
		docstatus: int
		currency: str

		@property
		def items(self) -> list[CompositeLine]: ...

		def get(self, key: str, /) -> object: ...

		def set(self, key: str, value: object, /) -> None: ...

		def is_new(self) -> bool: ...

		def get_doc_before_save(self) -> "CompositeDocument | None": ...


CHOICES = "composite_choices"
COMPOSITE_ID = "webshop_composite_id"
COMPOSITE_ITEM = "webshop_composite_item"
UNIT_QTY = "webshop_composite_unit_qty"
# Quotation Item → Sales Order Item → Sales Invoice Item: the mapper copies same-named fields along.
LINE_DOCTYPES = ("Quotation Item", "Sales Order Item", "Sales Invoice Item")

WEBSITE_ITEM_FIELDS = [
	{
		"fieldname": CHOICES,
		"fieldtype": "Table",
		"label": "Composite Choices",
		"options": "Webshop Composite Choice",
		"insert_after": "product_options",
		"description": "A product put together from parts: each slot's choices. Each chosen part is "
		"its own line at its own price; the product's own Item is not sold.",
	},
]

LINE_FIELDS = [
	{
		"fieldname": COMPOSITE_ID,
		"fieldtype": "Data",
		"label": "Composite",
		"insert_after": "item_name",
		"read_only": 1,
		"description": "The lines of one composite product share it.",
	},
	{
		"fieldname": COMPOSITE_ITEM,
		"fieldtype": "Link",
		"options": "Website Item",
		"label": "Composite Product",
		"insert_after": COMPOSITE_ID,
		"read_only": 1,
		"depends_on": COMPOSITE_ID,
	},
	{
		"fieldname": UNIT_QTY,
		"fieldtype": "Float",
		"label": "Quantity per Composite",
		"insert_after": COMPOSITE_ITEM,
		"read_only": 1,
		"hidden": 1,
	},
]


def is_upstream_line(row: "Document") -> bool:
	"""Upstream's cart (``update_cart``) finds and removes lines by item code: composite lines and lines with product
	options (#9: one item may be on several, one per configuration) aren't its own."""
	return not row.get(COMPOSITE_ID) and row.get(OPTIONS) in (None, "", "[]")


def add_composite_fields() -> None:
	"""Website Item's composite choices and the selling lines' composite group (install + patch; idempotent)."""
	create_custom_fields(
		{"Website Item": WEBSITE_ITEM_FIELDS, **{doctype: LINE_FIELDS for doctype in LINE_DOCTYPES}},
		update=True,
	)
