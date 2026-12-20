# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (product options, issue #9): Website Item's Product Options and the selling lines' chosen options, created
on install and by the ``add_product_options`` patch (idempotent: ``create_custom_fields`` updates them).

``OptionLine`` and ``OptionsDocument`` are a selling line and its document as the options read and write them; they
exist for the type checker only."""

from typing import TYPE_CHECKING

from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

if TYPE_CHECKING:
	from typing import Protocol

	class OptionLine(Protocol):
		"""A Quotation, Sales Order or Sales Invoice line with its chosen options."""

		name: str | None
		item_code: str
		item_name: str
		idx: int
		qty: float
		rate: float
		price_list_rate: float
		description: str | None
		webshop_options: str | None
		webshop_options_rate: float
		webshop_options_base_rate: float | None

		def get(self, key: str, /) -> object: ...

		def set(self, key: str, value: object, /) -> object: ...

		def precision(self, fieldname: str, /) -> int | None: ...

	class OptionsDocument(Protocol):
		"""A Quotation, Sales Order or Sales Invoice."""

		doctype: str

		@property
		def items(self) -> list[OptionLine]: ...

		def get(self, key: str, /) -> object: ...

		def calculate_taxes_and_totals(self) -> None: ...


PRODUCT_OPTIONS = "product_options"
OPTIONS = "webshop_options"
OPTIONS_RATE = "webshop_options_rate"
BASE_RATE = "webshop_options_base_rate"
# Quotation Item → Sales Order Item → Sales Invoice Item: the mapper copies same-named fields along.
LINE_DOCTYPES = ("Quotation Item", "Sales Order Item", "Sales Invoice Item")

WEBSITE_ITEM_FIELDS = [
	{
		"fieldname": PRODUCT_OPTIONS,
		"fieldtype": "Table MultiSelect",
		"label": "Product Options",
		"options": "Website Item Product Option",
		"insert_after": "on_backorder",
		"description": "Choices made on the product page (Webshop Product Option), priced on the line.",
	},
]

LINE_FIELDS = [
	{
		"fieldname": OPTIONS,
		"fieldtype": "Code",
		"options": "JSON",
		"label": "Product Options",
		"insert_after": "description",
		"read_only": 1,
		"description": "The options chosen online, with their prices; listed in the description.",
	},
	{
		"fieldname": OPTIONS_RATE,
		"fieldtype": "Currency",
		"options": "currency",
		"label": "Options Price (per unit)",
		"insert_after": OPTIONS,
		"read_only": 1,
		"depends_on": OPTIONS,
		"description": "Included in the Price List Rate.",
	},
	{
		"fieldname": BASE_RATE,
		"fieldtype": "Currency",
		"options": "currency",
		"label": "Price List Rate before Options",
		"insert_after": OPTIONS_RATE,
		"read_only": 1,
		"hidden": 1,
	},
]


def add_product_option_fields() -> None:
	"""Website Item's Product Options and the selling lines' option fields (install + patch; idempotent)."""
	create_custom_fields(
		{"Website Item": WEBSITE_ITEM_FIELDS, **{doctype: LINE_FIELDS for doctype in LINE_DOCTYPES}},
		update=True,
	)
