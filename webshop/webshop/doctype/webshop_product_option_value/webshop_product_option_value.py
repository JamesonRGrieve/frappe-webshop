# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (product options, issue #9): one choice of a Select option, with its price."""

from frappe.model.document import Document


class WebshopProductOptionValue(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
		price_modifier: DF.Float
		value: DF.Data
	# end: auto-generated types
