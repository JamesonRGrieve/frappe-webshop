# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (catalog mode, issue #8): the Website Item field, created on install and by the ``add_catalog_mode`` patch
(idempotent: ``create_custom_fields`` updates it)."""

from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

CATALOG_ONLY = "catalog_only"

WEBSITE_ITEM_FIELDS = [
	{
		"fieldname": CATALOG_ONLY,
		"fieldtype": "Check",
		"label": "Catalog Only",
		"insert_after": "on_backorder",
		"description": "Shown without add-to-cart: the price as the store shows prices, and the store's contact-us "
		"button. The cart refuses it.",
	},
]


def add_catalog_mode_fields() -> None:
	"""Website Item's Catalog Only check (install + patch; idempotent)."""
	create_custom_fields({"Website Item": WEBSITE_ITEM_FIELDS}, update=True)
