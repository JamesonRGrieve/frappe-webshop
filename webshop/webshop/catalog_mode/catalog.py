# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (catalog mode, issue #8): which items are shown without add-to-cart, and the cart's refusal of them."""

import frappe
from frappe import _

from webshop.webshop.catalog_mode.fields import CATALOG_ONLY


def is_catalog_only(item_code):
	"""Whether ``item_code``'s Website Item (or, for a variant without one, its template's) is shown without
	add-to-cart."""
	if not item_code:
		return False
	if frappe.db.exists("Website Item", {"item_code": item_code}):
		return bool(frappe.db.get_value("Website Item", {"item_code": item_code}, CATALOG_ONLY))
	template = frappe.get_cached_value("Item", item_code, "variant_of")
	return bool(template and frappe.db.get_value("Website Item", {"item_code": template}, CATALOG_ONLY))


def mark_catalog_only(item, item_code):
	"""Sets ``item``'s ``catalog_only`` (a product-info dict or a listing row), which the product page's and the
	product cards' add-to-cart buttons read."""
	item["catalog_only"] = is_catalog_only(item_code)
	return item


def refuse_catalog_items(doc, method=None):
	"""A cart Quotation (``Shopping Cart``) can't hold a catalog-only item."""
	if doc.get("order_type") != "Shopping Cart":
		return
	for row in doc.get("items") or []:
		if is_catalog_only(row.item_code):
			frappe.throw(
				_("Row #{0}: Item {1} can't be ordered online; please contact us about it.").format(
					row.idx, frappe.bold(row.item_code)
				),
				title=_("Not Sold Online"),
			)
