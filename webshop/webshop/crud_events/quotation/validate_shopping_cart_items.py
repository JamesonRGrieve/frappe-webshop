from typing import TYPE_CHECKING, cast

import frappe
from frappe import _

from webshop.webshop.store import get_current_store, sells_in_store

if TYPE_CHECKING:
	from erpnext.selling.doctype.quotation_item.quotation_item import QuotationItem


def execute(doc, method=None):
	if doc.order_type != "Shopping Cart":
		return

	webshop_settings = frappe.get_cached_doc("Webshop Settings")
	# fork (multi-store): on a store's host, only that store's Website Items count: its own, and those
	# that list it among their further stores
	store = get_current_store()

	def store_web_item(item_code: str):
		name = frappe.db.exists("Website Item", {"item_code": item_code})
		return name if name and (not store or sells_in_store(name, store)) else None

	for item in doc.items:
		row: QuotationItem = cast("QuotationItem", item)
		item_code = cast("str", row.item_code)
		has_web_item = store_web_item(item_code)

		# If variant is unpublished but template is published: valid
		template = frappe.get_cached_value("Item", item_code, "variant_of")
		if template and not has_web_item:
			has_web_item = store_web_item(cast("str", template))

		if store and not has_web_item:
			frappe.throw(
				_("Row #{0}: Item {1} is not sold in this store").format(row.idx, frappe.bold(item_code)),
				title=_("Unavailable Item"),
			)

		if not has_web_item and not webshop_settings.allow_non_website_items_in_cart_quotation:
			frappe.throw(
				_("Row #{0}: Item {1} must have a Website Item for Shopping Cart Quotations").format(
					row.idx, frappe.bold(item_code)
				),
				title=_("Unpublished Item"),
			)
