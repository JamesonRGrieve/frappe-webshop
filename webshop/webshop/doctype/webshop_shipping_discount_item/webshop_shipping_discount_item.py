# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (shipping discounts): one item, or item group, whose share of the shipping charge a discount is limited to."""

from frappe.model.document import Document


class WebshopShippingDiscountItem(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		item_code: DF.Link | None
		item_group: DF.Link | None
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
	# end: auto-generated types
