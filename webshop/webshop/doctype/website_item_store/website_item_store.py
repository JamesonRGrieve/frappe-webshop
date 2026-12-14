# SPDX-License-Identifier: AGPL-3.0-or-later
# Fork (multi-store): a further Webshop Store a Website Item is also sold in.
from frappe.model.document import Document


class WebsiteItemStore(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
		webshop_store: DF.Link
	# end: auto-generated types
