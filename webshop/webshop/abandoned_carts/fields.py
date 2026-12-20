# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (abandoned carts, issue #16): Webshop Settings' marketing fields (a store has the same in its own schema) and
the cart Quotation's reminder mark, created on install and by the ``add_abandoned_carts`` patch (idempotent)."""

from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

MARKETING_FIELDS = (
	"offers_email_group",
	"abandoned_cart_reminders",
	"abandoned_cart_hours",
	"abandoned_cart_link_days",
)
REMINDED_ON = "abandoned_cart_reminded_on"

SETTINGS_FIELDS = [
	{
		"fieldname": "marketing_section",
		"fieldtype": "Section Break",
		"label": "Marketing Email",
		"insert_after": "redirect_on_action",
		"collapsible": 1,
	},
	{
		"fieldname": "offers_email_group",
		"fieldtype": "Link",
		"label": "Marketing List",
		"options": "Email Group",
		"insert_after": "marketing_section",
		"description": 'The marketing list of carts of no store: addresses that ticked "Email me offers" '
		"at checkout or sign-up. Only they get marketing email, such as cart reminders; each has an "
		"unsubscribe link.",
	},
	{
		"fieldname": "abandoned_cart_reminders",
		"fieldtype": "Check",
		"label": "Abandoned Cart Reminders",
		"insert_after": "offers_email_group",
		"default": "0",
		"description": "Remind a customer on the marketing list, once, of a cart left without ordering, "
		"with a link that restores it.",
	},
	{
		"fieldname": "abandoned_cart_hours",
		"fieldtype": "Int",
		"label": "Remind After (Hours)",
		"insert_after": "abandoned_cart_reminders",
		"default": "24",
		"non_negative": 1,
		"depends_on": "abandoned_cart_reminders",
	},
	{
		"fieldname": "abandoned_cart_link_days",
		"fieldtype": "Int",
		"label": "Restore Link Valid (Days)",
		"insert_after": "abandoned_cart_hours",
		"default": "7",
		"non_negative": 1,
		"depends_on": "abandoned_cart_reminders",
	},
]

QUOTATION_FIELDS = [
	{
		"fieldname": REMINDED_ON,
		"fieldtype": "Datetime",
		"label": "Abandoned Cart Reminded On",
		"insert_after": "webshop_store",
		"read_only": 1,
		"no_copy": 1,
		"depends_on": REMINDED_ON,
	},
]


def add_abandoned_cart_fields() -> None:
	"""Webshop Settings' marketing fields and Quotation's reminder mark (install + patch; idempotent)."""
	create_custom_fields({"Webshop Settings": SETTINGS_FIELDS, "Quotation": QUOTATION_FIELDS}, update=True)
