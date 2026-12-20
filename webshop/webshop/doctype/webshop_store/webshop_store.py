# SPDX-License-Identifier: AGPL-3.0-or-later
import frappe
from frappe.model.document import Document
from webshop.webshop.store import overlay_store


class WebshopStore(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		abandoned_cart_hours: DF.Int
		abandoned_cart_link_days: DF.Int
		abandoned_cart_reminders: DF.Check
		allow_items_not_in_stock: DF.Check
		company: DF.Link
		default_customer_group: DF.Link
		enable_checkout: DF.Check
		enabled: DF.Check
		hide_price_for_guest: DF.Check
		listing_intro: DF.HTMLEditor | None
		offers_email_group: DF.Link | None
		order_terms: DF.TextEditor | None
		payment_gateway_account: DF.Link | None
		payment_success_url: DF.Literal["", "Orders", "Invoices", "My Account"]
		price_list: DF.Link
		quotation_series: DF.Data
		save_quotations_as_draft: DF.Check
		show_contact_us_button: DF.Check
		show_price: DF.Check
		show_quantity_in_website: DF.Check
		show_stock_availability: DF.Check
		store_name: DF.Data
	# end: auto-generated types

	def validate(self) -> None:
		# Several stores may sell as one company: orders record their store, so nothing is
		# looked up by company.
		self.validate_pricing()

	def validate_pricing(self) -> None:
		# Reuse Webshop Settings' own checks against this store's company and price list.
		overlay_store(frappe.get_single("Webshop Settings"), self).validate_price_list_exchange_rate()
