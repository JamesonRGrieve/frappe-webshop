# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (returns, issue #13): what of an order can be returned, and the ERPNext return documents a request makes.

A line can be returned up to what was delivered of it, less what other requests (not rejected) already ask for.
On Received, the request's lines are taken back against the order's submitted Delivery Notes (oldest first, each
at most what is left to return of it, as ERPNext's own return mapping counts it), as one submitted return Delivery
Note per Delivery Note: the goods are back in stock. On Refunded, the same against the order's submitted Sales
Invoices, as return Sales Invoices (credit notes) that don't move stock again."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol, cast

import frappe
from erpnext.controllers.sales_and_purchase_return import make_return_doc
from frappe import _
from frappe.utils.data import flt

if TYPE_CHECKING:
	from frappe.database.database import FieldValue, Row
	from frappe.model.document import Document
	from webshop.webshop.doctype.webshop_return_request.webshop_return_request import WebshopReturnRequest

REQUEST = "Webshop Return Request"
OPEN = ("Requested", "Approved", "Received", "Refunded")


class ReturnLine(Protocol):
	"""A line of a return Delivery Note or Sales Invoice, as ``take_back`` reads and sets it."""

	so_detail: str | None
	qty: float
	stock_qty: float
	conversion_factor: float
	idx: int


class ReturnDocument(Protocol):
	"""A return document's lines, as ``take_back`` reads and replaces them."""

	@property
	def items(self) -> Sequence[ReturnLine]: ...
	def set(self, key: str, value: list[ReturnLine]) -> object: ...


@dataclass(frozen=True)
class ReturnableLine:
	"""A line of an order with something left to return."""

	name: str
	item_code: str
	item_name: str
	rate: float
	delivered_qty: float
	returnable: float


@dataclass(frozen=True)
class Returns:
	"""The order page's returns: a Sales Order's requests, and whether anything is left to request."""

	requests: list["Row"]
	can_request: bool


def number(value: "FieldValue | None") -> float:
	return flt(cast("float | str | None", value))


def requested_qty(sales_order: str, exclude: str | None = None) -> dict[str, float]:
	"""Order line → the quantity requests of ``sales_order`` not rejected ask to return, ``exclude`` aside."""
	filters: dict[str, object] = {"sales_order": sales_order, "status": ("in", OPEN)}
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
	asked: dict[str, float] = {}
	for row in rows:
		line = str(row["sales_order_item"])
		asked[line] = asked.get(line, 0) + number(row["qty"])
	return asked


def returnable_lines(sales_order: str, exclude: str | None = None) -> list[ReturnableLine]:
	"""The lines of submitted ``sales_order`` with something left to return: name, item, delivered, returnable."""
	if frappe.db.get_value("Sales Order", sales_order, "docstatus") != 1:
		return []
	asked = requested_qty(sales_order, exclude)
	rows = frappe.get_all(
		"Sales Order Item",
		filters={"parent": sales_order, "parenttype": "Sales Order"},
		fields=["name", "item_code", "item_name", "rate", "delivered_qty"],
		order_by="idx",
	)
	lines = [
		ReturnableLine(
			name=str(row["name"]),
			item_code=str(row["item_code"]),
			item_name=str(row["item_name"]),
			rate=number(row["rate"]),
			delivered_qty=number(row["delivered_qty"]),
			returnable=number(row["delivered_qty"]) - asked.get(str(row["name"]), 0),
		)
		for row in rows
	]
	return [line for line in lines if line.returnable > 0]


def return_documents(doctype: str, request: "WebshopReturnRequest") -> list[str]:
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
	made: list[str] = []
	for source in sources:
		ret: Document = make_return_doc(doctype, source)
		if take_back(cast("ReturnDocument", ret), wanted):
			if doctype == "Sales Invoice":
				ret.set("update_stock", 0)
			ret.flags.ignore_permissions = True
			ret.insert()
			ret.submit()
			made.append(str(ret.name))
	short = [line for line, qty in wanted.items() if qty > 0]
	if short:
		message = _("{0}: {1} of the returned lines can't be taken back; nothing is left to return of them.")
		frappe.throw(message.format(_(doctype), len(short)), title=_("Nothing to Return"))
	return made


def take_back[D: ReturnDocument](ret: D, wanted: dict[str, float]) -> D | None:
	"""Keeps in return document ``ret`` only what ``wanted`` (order line → quantity, reduced as it is taken) asks
	for, each line at most what is left to return of it; None when nothing is."""
	kept: list[ReturnLine] = []
	for row in ret.items:
		line = row.so_detail or ""
		take = min(wanted.get(line, 0), -flt(row.qty))
		if take <= 0:
			continue
		row.qty = -take
		row.stock_qty = -take * flt(row.conversion_factor or 1)
		wanted[line] -= take
		kept.append(row)
	if not kept:
		return None
	ret.set("items", kept)
	for idx, row in enumerate(ret.items, 1):
		row.idx = idx
	return ret


def webshop_returns(doctype: str, name: str) -> Returns:
	"""Jinja (the order page): a Sales Order's return requests, and whether anything is left to request."""
	if doctype != "Sales Order":
		return Returns(requests=[], can_request=False)
	requests = frappe.get_all(
		REQUEST,
		filters={"sales_order": name},
		fields=["name", "status", "requested_on", "resolution_note"],
		order_by="creation desc",
	)
	return Returns(requests=requests, can_request=bool(returnable_lines(name)))
