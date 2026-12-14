# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (coupon limits): one customer a Coupon Code is for (``eligible_customers``)."""

from frappe.model.document import Document


class WebshopCouponCustomer(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		customer: DF.Link
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
	# end: auto-generated types
