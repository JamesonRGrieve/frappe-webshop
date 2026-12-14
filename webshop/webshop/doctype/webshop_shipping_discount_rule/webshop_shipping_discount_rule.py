# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (shipping discounts): one Shipping Rule a Pricing Rule's shipping discount is limited to."""

from frappe.model.document import Document


class WebshopShippingDiscountRule(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
		shipping_rule: DF.Link
	# end: auto-generated types
