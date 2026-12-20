# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (pre-orders, issue #7): the fields on Website Item and on the selling lines, created on install and by the
``add_preorders`` patch (idempotent: ``create_custom_fields`` updates them)."""

from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

ALLOW_PREORDER = "allow_preorder"
AVAILABLE_ON = "preorder_available_on"
IS_PREORDER = "is_preorder"
# Quotation Item → Sales Order Item → Sales Invoice Item: the mapper copies same-named fields along.
LINE_DOCTYPES = ("Quotation Item", "Sales Order Item", "Sales Invoice Item")

WEBSITE_ITEM_FIELDS = [
	{
		"fieldname": ALLOW_PREORDER,
		"fieldtype": "Check",
		"label": "Allow Pre-order",
		"insert_after": "catalog_only",
		"description": "Out of stock, it sells as a pre-order (the checkout's stock check is skipped for it).",
	},
	{
		"fieldname": AVAILABLE_ON,
		"fieldtype": "Date",
		"label": "Pre-order Available On",
		"insert_after": ALLOW_PREORDER,
		"depends_on": ALLOW_PREORDER,
		"description": "When it is expected, shown to customers. Empty: no date shown.",
	},
]

LINE_FIELDS = [
	{
		"fieldname": IS_PREORDER,
		"fieldtype": "Check",
		"label": "Pre-order",
		"insert_after": "item_name",
		"read_only": 1,
		"in_list_view": 0,
		"description": "Ordered online as a pre-order: it was out of stock.",
	},
	{
		"fieldname": AVAILABLE_ON,
		"fieldtype": "Date",
		"label": "Pre-order Available On",
		"insert_after": IS_PREORDER,
		"read_only": 1,
		"depends_on": IS_PREORDER,
	},
]


def add_preorder_fields() -> None:
	"""Website Item's pre-order settings and the selling lines' pre-order flag (install + patch; idempotent)."""
	create_custom_fields(
		{"Website Item": WEBSITE_ITEM_FIELDS, **{doctype: LINE_FIELDS for doctype in LINE_DOCTYPES}},
		update=True,
	)
