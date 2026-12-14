# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (returns, issue #13): what of an order can be returned, and the ERPNext return documents a request makes.

A line can be returned up to what was delivered of it, less what other requests (not rejected) already ask for.
On Received, the request's lines are taken back against the order's submitted Delivery Notes (oldest first, each
at most what is left to return of it, as ERPNext's own return mapping counts it), as one submitted return Delivery
Note per Delivery Note: the goods are back in stock. On Refunded, the same against the order's submitted Sales
Invoices, as return Sales Invoices (credit notes) that don't move stock again."""

import frappe
from erpnext.controllers.sales_and_purchase_return import make_return_doc
from frappe import _
from frappe.utils import flt

REQUEST = "Webshop Return Request"
OPEN = ("Requested", "Approved", "Received", "Refunded")


def requested_qty(sales_order, exclude=None):
	"""Order line → the quantity requests of ``sales_order`` not rejected ask to return, ``exclude`` aside."""
	filters = {"sales_order": sales_order, "status": ("in", OPEN)}
	if exclude:
		filters["name"] = ("!=", exclude)
	requests = frappe.get_all(REQUEST, filters=filters, pluck="name")
	if not requests:
		return {}
	rows = frappe.get_all(
		"Webshop Return Request Item",
		filters={"parent": ("in", requests), "parenttype": REQUEST},
		fields=["sales_order_item", "qty"],
	)
	asked = {}
	for row in rows:
		asked[row.sales_order_item] = asked.get(row.sales_order_item, 0) + flt(row.qty)
	return asked


def returnable_lines(sales_order, exclude=None):
	"""The lines of submitted ``sales_order`` with something left to return: name, item, delivered, returnable."""
	if frappe.db.get_value("Sales Order", sales_order, "docstatus") != 1:
		return []
	asked = requested_qty(sales_order, exclude)
	lines = frappe.get_all(
		"Sales Order Item",
		filters={"parent": sales_order, "parenttype": "Sales Order"},
		fields=["name", "item_code", "item_name", "rate", "delivered_qty"],
		order_by="idx",
	)
	for line in lines:
		line.returnable = flt(line.delivered_qty) - asked.get(line.name, 0)
	return [line for line in lines if line.returnable > 0]


def return_documents(doctype, request):
	"""Takes ``request``'s lines back against its order's submitted ``doctype`` (Delivery Note or Sales Invoice):
	one submitted return per source document with any of them. The returns' names."""
	wanted = {row.sales_order_item: flt(row.qty) for row in request.items}
	child = f"{doctype} Item"
	parents = frappe.get_all(
		child,
		filters={"so_detail": ("in", list(wanted)), "docstatus": 1, "parenttype": doctype},
		pluck="parent",
		distinct=True,
	)
	sources = frappe.get_all(
		doctype,
		filters={"name": ("in", parents or [""]), "is_return": 0, "docstatus": 1},
		order_by="posting_date asc, creation asc",
		pluck="name",
	)
	made = []
	for source in sources:
		ret = take_back(make_return_doc(doctype, source), wanted)
		if ret:
			if doctype == "Sales Invoice":
				ret.update_stock = 0
			ret.flags.ignore_permissions = True
			ret.insert()
			ret.submit()
			made.append(ret.name)
	short = [line for line, qty in wanted.items() if qty > 0]
	if short:
		message = _("{0}: {1} of the returned lines can't be taken back; nothing is left to return of them.")
		frappe.throw(message.format(_(doctype), len(short)), title=_("Nothing to Return"))
	return made


def take_back(ret, wanted):
	"""Keeps in return document ``ret`` only what ``wanted`` (order line → quantity, reduced as it is taken) asks
	for, each line at most what is left to return of it; None when nothing is."""
	kept = []
	for row in ret.items:
		take = min(wanted.get(row.so_detail, 0), -flt(row.qty))
		if take <= 0:
			continue
		row.qty = -take
		row.stock_qty = -take * flt(row.conversion_factor or 1)
		wanted[row.so_detail] -= take
		kept.append(row)
	if not kept:
		return None
	ret.set("items", kept)
	for idx, row in enumerate(ret.items, 1):
		row.idx = idx
	return ret


def webshop_returns(doctype, name):
	"""Jinja (the order page): a Sales Order's return requests, and whether anything is left to request."""
	if doctype != "Sales Order":
		return frappe._dict(requests=[], can_request=False)
	requests = frappe.get_all(
		REQUEST,
		filters={"sales_order": name},
		fields=["name", "status", "requested_on", "resolution_note"],
		order_by="creation desc",
	)
	return frappe._dict(requests=requests, can_request=bool(returnable_lines(name)))
