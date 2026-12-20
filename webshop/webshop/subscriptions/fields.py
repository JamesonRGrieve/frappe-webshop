# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (subscriptions, issue #11): Website Item's selling plans, the selling lines' plan, the Sales Order line's
Subscription and the Subscription's order, created on install and by the ``add_subscriptions`` patch (idempotent:
``create_custom_fields`` updates them).

``PlanLine`` and ``PlanDocument`` are a selling line and its document as the plans read and write them; they exist
for the type checker only."""

from typing import TYPE_CHECKING

from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

if TYPE_CHECKING:
	from typing import Protocol

	from webshop.webshop.product_options.fields import OptionLine

	class PlanLine(OptionLine, Protocol):
		"""A Quotation, Sales Order or Sales Invoice line, perhaps bought on a selling plan."""

		name: str | None
		warehouse: str | None
		webshop_selling_plan: str | None
		webshop_subscription: str | None

		def get(self, key: str, /) -> object: ...

		def db_set(self, fieldname: str, value: object, /) -> None: ...

	class PlanDocument(Protocol):
		"""A Quotation, Sales Order or Sales Invoice."""

		doctype: str
		name: str | None
		company: str
		currency: str

		@property
		def items(self) -> list[PlanLine]: ...

		def get(self, key: str, /) -> object: ...

		def calculate_taxes_and_totals(self) -> None: ...


SELLING_PLANS = "selling_plans"
LINE_PLAN = "webshop_selling_plan"
LINE_SUBSCRIPTION = "webshop_subscription"
SUBSCRIPTION_ORDER = "webshop_sales_order"
# Quotation Item → Sales Order Item → Sales Invoice Item: the mapper copies same-named fields along.
LINE_DOCTYPES = ("Quotation Item", "Sales Order Item", "Sales Invoice Item")

WEBSITE_ITEM_FIELDS = [
	{
		"fieldname": SELLING_PLANS,
		"fieldtype": "Table MultiSelect",
		"label": "Selling Plans",
		"options": "Website Item Selling Plan",
		"insert_after": "composite_choices",
		"description": "Subscriptions the product may be bought on (each plan's item must be this item).",
	},
]

LINE_FIELDS: list[dict[str, str | int]] = [
	{
		"fieldname": LINE_PLAN,
		"fieldtype": "Link",
		"options": "Webshop Selling Plan",
		"label": "Selling Plan",
		"insert_after": "webshop_composite_unit_qty",
		"description": "Bought by subscription: priced at the plan's rate; the Sales Order starts "
		"its Subscription.",
	},
]

ORDER_LINE_FIELDS: list[dict[str, str | int]] = [
	{
		"fieldname": LINE_SUBSCRIPTION,
		"fieldtype": "Link",
		"options": "Subscription",
		"label": "Subscription",
		"insert_after": LINE_PLAN,
		"read_only": 1,
		"no_copy": 1,
		"depends_on": LINE_PLAN,
	},
]

SUBSCRIPTION_FIELDS = [
	{
		"fieldname": SUBSCRIPTION_ORDER,
		"fieldtype": "Link",
		"options": "Sales Order",
		"label": "Webshop Order",
		"insert_after": "party",
		"read_only": 1,
		"no_copy": 1,
		"description": "The order that paid the first period; each renewal invoice is delivered to "
		"its address.",
	},
]


def add_subscription_fields() -> None:
	"""Website Item's selling plans, the lines' plan and Subscription, the Subscription's order (install + patch)."""
	fields = {doctype: list(LINE_FIELDS) for doctype in LINE_DOCTYPES}
	fields["Sales Order Item"] += ORDER_LINE_FIELDS
	create_custom_fields(
		{"Website Item": WEBSITE_ITEM_FIELDS, "Subscription": SUBSCRIPTION_FIELDS, **fields}, update=True
	)
