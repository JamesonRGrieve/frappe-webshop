# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (product options, issue #9): an option a Website Item offers (its Product Options)."""

from frappe.model.document import Document


class WebsiteItemProductOption(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		option: DF.Link
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
	# end: auto-generated types
