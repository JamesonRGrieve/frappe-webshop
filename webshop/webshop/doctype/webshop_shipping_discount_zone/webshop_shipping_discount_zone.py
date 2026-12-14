# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (shipping discounts): one destination (a country, or a state of it) a shipping discount is limited to."""

from frappe.model.document import Document


class WebshopShippingDiscountZone(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		country: DF.Link
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
		state: DF.Data | None
	# end: auto-generated types
