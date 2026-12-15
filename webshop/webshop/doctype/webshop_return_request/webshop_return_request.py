# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (returns, issue #13): a customer's request to send back delivered goods of a web order.

Requested (by the customer, ``returns.portal``) → Approved or Rejected → Received (the goods are back: return
Delivery Notes, ``returns.return_documents``) → Refunded (credit notes). Each line returns at most what is left of
its order line: delivered, less what other requests not rejected ask for. Lines are fixed once approved."""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils.data import flt
from webshop.webshop.returns.returns import return_documents, returnable_lines

NEXT: dict[str, tuple[str, ...]] = {
	"Requested": ("Approved", "Rejected"),
	"Approved": ("Received", "Rejected"),
	"Received": ("Refunded",),
	"Rejected": (),
	"Refunded": (),
}


class WebshopReturnRequest(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF
		from webshop.webshop.doctype.webshop_return_request_item.webshop_return_request_item import (
			WebshopReturnRequestItem,
		)

		company: DF.Link | None
		contact_email: DF.Data | None
		credit_notes: DF.SmallText | None
		customer: DF.Link | None
		items: DF.Table[WebshopReturnRequestItem]
		reason: DF.SmallText | None
		requested_on: DF.Datetime | None
		resolution_note: DF.SmallText | None
		return_delivery_notes: DF.SmallText | None
		sales_order: DF.Link
		status: DF.Literal["Requested", "Approved", "Rejected", "Received", "Refunded"]
		webshop_store: DF.Link | None
	# end: auto-generated types

	def validate(self) -> None:
		before = self.get_doc_before_save()
		self.validate_status(before.status if before else None)
		if self.status == "Requested":
			self.validate_lines()
		elif before and lines_of(before) != lines_of(self):
			frappe.throw(_("The lines of a return request can't change once it is approved."))

	def validate_status(self, previous: str | None) -> None:
		if previous is None:
			if self.status != "Requested":
				frappe.throw(_("A return request starts as Requested."))
		elif self.status != previous and self.status not in NEXT[previous]:
			frappe.throw(
				_("A return request can't go from {0} to {1}.").format(_(previous), _(self.status)),
				title=_("Invalid Status"),
			)

	def validate_lines(self) -> None:
		"""Every line is of the order, returns something, and at most what is left to return of it."""
		lines = {line.name: line for line in returnable_lines(self.sales_order, exclude=self.name or None)}
		self.set("items", [row for row in self.items if flt(row.qty) > 0])
		if not self.items:
			frappe.throw(_("Choose at least one item to return."))
		seen: set[str] = set()
		for row in self.items:
			line = lines.get(row.sales_order_item)
			if not line or row.sales_order_item in seen:
				message = _("Row #{0}: not a returnable line of order {1}.")
				frappe.throw(message.format(row.idx, self.sales_order))
			seen.add(row.sales_order_item)
			if flt(row.qty) > line.returnable:
				message = _("Row #{0}: at most {1} of {2} can be returned.")
				frappe.throw(message.format(row.idx, line.returnable, line.item_name))
			row.update({"item_code": line.item_code, "item_name": line.item_name, "rate": line.rate})

	def on_update(self) -> None:
		if self.status == "Received" and not self.return_delivery_notes:
			self.db_set("return_delivery_notes", "\n".join(return_documents("Delivery Note", self)))
		if self.status == "Refunded" and not self.credit_notes:
			self.db_set("credit_notes", "\n".join(return_documents("Sales Invoice", self)))


def lines_of(doc: WebshopReturnRequest) -> list[tuple[str, float]]:
	return sorted((row.sales_order_item, flt(row.qty)) for row in doc.items)
