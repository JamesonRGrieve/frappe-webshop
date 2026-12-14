# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (composite products, issue #10): Website Item's composite choices and the selling lines' composite group,
created on install and by the ``add_composites`` patch (idempotent: ``create_custom_fields`` updates them)."""

from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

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


def is_upstream_line(row):
	"""Upstream's cart (``update_cart``) finds and removes lines by item code: composite lines aren't its own."""
	return not row.get(COMPOSITE_ID)


def add_composite_fields():
	"""Website Item's composite choices and the selling lines' composite group (install + patch; idempotent)."""
	create_custom_fields(
		{"Website Item": WEBSITE_ITEM_FIELDS, **{doctype: LINE_FIELDS for doctype in LINE_DOCTYPES}},
		update=True,
	)
