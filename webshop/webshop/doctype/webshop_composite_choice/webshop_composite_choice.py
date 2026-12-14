# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (composite products, issue #10): one item a composite product's slot may be filled with."""

from frappe.model.document import Document


class WebshopCompositeChoice(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		item_code: DF.Link
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
		qty: DF.Float
		required: DF.Check
		slot: DF.Data
	# end: auto-generated types
