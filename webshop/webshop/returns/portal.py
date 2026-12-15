# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (returns, issue #13): the customer's side. The return request page (``www/return-request``) lists what of
their order is left to return; its form posts here, without script: a quantity per order line (``qty_<line>``) and a
reason. Only the logged-in owner of the order (its portal permission) may ask."""

from typing import TYPE_CHECKING

import frappe
from frappe import _
from frappe.utils.data import flt, now_datetime
from webshop.webshop.returns.returns import REQUEST, returnable_lines

if TYPE_CHECKING:
	from erpnext.selling.doctype.sales_order.sales_order import SalesOrder

QTY_PREFIX = "qty_"


def own_order(sales_order: str | None) -> "SalesOrder":
	"""``sales_order``, when the logged-in user may see it on the portal; else PermissionError."""
	if frappe.session.user == "Guest":
		frappe.throw(_("Log in to ask for a return."), frappe.PermissionError)
	if not (sales_order and frappe.db.exists("Sales Order", sales_order)):
		frappe.throw(_("Order not found."), frappe.DoesNotExistError)
	order = frappe.get_doc("Sales Order", str(sales_order))
	if not frappe.has_website_permission(order):
		frappe.throw(_("Not Permitted"), frappe.PermissionError)
	return order


@frappe.whitelist(methods=["POST"])
def request_return(sales_order: str, reason: str | None = None, **quantities: str) -> str:
	"""Makes the logged-in customer's return request of ``sales_order``, then back to the order page."""
	order = own_order(sales_order)
	lines = {line.name: line for line in returnable_lines(str(order.name))}
	items: list[dict[str, object]] = []
	for key, value in quantities.items():
		line = key.removeprefix(QTY_PREFIX)
		if key.startswith(QTY_PREFIX) and line in lines and flt(value) > 0:
			items.append({"sales_order_item": line, "qty": flt(value)})
	request = frappe.get_doc(
		{
			"doctype": REQUEST,
			"sales_order": order.name,
			"reason": reason,
			"contact_email": frappe.session.user,
			"requested_on": now_datetime(),
			"items": items,
		}
	)
	request.insert(ignore_permissions=True)
	frappe.local.response["type"] = "redirect"
	frappe.local.response["location"] = f"/orders/{order.name}"
	return str(request.name)
