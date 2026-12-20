# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (product options, issue #9): a non-variant choice on a product, with its price (``product_options``)."""

import frappe
from frappe import _
from frappe.model.document import Document


class WebshopProductOption(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF
		from webshop.webshop.doctype.webshop_product_option_value.webshop_product_option_value import (
			WebshopProductOptionValue,
		)

		allowed_file_types: DF.SmallText | None
		description: DF.SmallText | None
		label: DF.Data | None
		max_file_size_mb: DF.Float
		option_name: DF.Data
		option_type: DF.Literal["Select", "Text", "Date", "File"]
		price_modifier: DF.Float
		price_type: DF.Literal["Flat", "Percentage"]
		required: DF.Check
		values: DF.Table[WebshopProductOptionValue]
	# end: auto-generated types

	def validate(self) -> None:
		if self.option_type == "Select":
			names = [row.value for row in self.values]
			if not names:
				frappe.throw(_("A Select option needs at least one choice."))
			if len(set(names)) != len(names):
				frappe.throw(_("Each choice can be listed once."))
		else:
			self.set("values", [])
