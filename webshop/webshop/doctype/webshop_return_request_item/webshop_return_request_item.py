# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (returns, issue #13): one order line, and how much of it, a return request sends back."""

from frappe.model.document import Document


class WebshopReturnRequestItem(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		item_code: DF.Link | None
		item_name: DF.Data | None
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
		qty: DF.Float
		rate: DF.Currency
		sales_order_item: DF.Data
	# end: auto-generated types
