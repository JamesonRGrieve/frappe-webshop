# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (languages, issue #12): Webshop Settings' choice of the shop's Email Templates, created on install and by the
``add_email_templates`` patch (idempotent: ``create_custom_fields`` updates them). The templates themselves ship as
fixtures (``fixtures/email_template.json``), so staff edit their text in the desk and migrate keeps them."""

from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

ABANDONED_CART_TEMPLATE = "Webshop Abandoned Cart"
ORDER_CONFIRMATION_TEMPLATE = "Webshop Order Confirmation"
ABANDONED_CART_FIELD = "abandoned_cart_email_template"
ORDER_CONFIRMATION_FIELD = "order_confirmation_email_template"

SETTINGS_FIELDS = [
	{
		"fieldname": ABANDONED_CART_FIELD,
		"fieldtype": "Link",
		"label": "Cart Reminder Template",
		"options": "Email Template",
		"insert_after": "abandoned_cart_link_days",
		"default": ABANDONED_CART_TEMPLATE,
		"description": "The cart reminder's subject and text, rendered in the cart's language.",
	},
	{
		"fieldname": ORDER_CONFIRMATION_FIELD,
		"fieldtype": "Link",
		"label": "Order Confirmation Template",
		"options": "Email Template",
		"insert_after": ABANDONED_CART_FIELD,
		"description": f"Set (e.g. {ORDER_CONFIRMATION_TEMPLATE}) to email the customer each order placed in the "
		"shop, in the order's language. Empty: no confirmation.",
	},
]


def add_email_template_fields() -> None:
	"""Webshop Settings' Email Template choices (install + patch; idempotent)."""
	create_custom_fields({"Webshop Settings": SETTINGS_FIELDS}, update=True)
