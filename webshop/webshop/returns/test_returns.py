# SPDX-License-Identifier: AGPL-3.0-or-later
"""Returns (fork, issue #13) against a real test site: what of an order is left to return, the customer's request,
the status flow, restocking on Received (return Delivery Notes) and the credit note on Refunded."""

import importlib
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, cast
from unittest.mock import patch

import frappe
from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note
from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order
from erpnext.stock.doctype.delivery_note.delivery_note import make_sales_invoice
from erpnext.stock.doctype.stock_entry.stock_entry_utils import make_stock_entry
from frappe.tests.utils import FrappeTestCase
from frappe.utils.data import flt
from webshop.tests.typed_helpers import page_context
from webshop.webshop.returns import portal, returns
from webshop.webshop.returns.returns import REQUEST, ReturnLine

if TYPE_CHECKING:
	from erpnext.accounts.doctype.sales_invoice.sales_invoice import SalesInvoice
	from erpnext.selling.doctype.sales_order.sales_order import SalesOrder
	from erpnext.stock.doctype.delivery_note.delivery_note import DeliveryNote
	from webshop.webshop.doctype.webshop_return_request.webshop_return_request import WebshopReturnRequest

ITEM = "_Test Item"
WAREHOUSE = "_Test Warehouse - _TC"
USER = "test_returns@example.com"


def order(qty: float = 10) -> "SalesOrder":
	"""A submitted Sales Order of ``qty`` x _Test Item."""
	so: SalesOrder = make_sales_order(item_code=ITEM, qty=qty, rate=100, warehouse=WAREHOUSE)
	return so


def deliver(so: "SalesOrder", qty: float | None = None) -> "DeliveryNote":
	"""Delivers ``qty`` (all unless given) of ``so``'s line."""
	make_stock_entry(item_code=ITEM, qty=qty or so.items[0].qty, to_warehouse=WAREHOUSE, rate=50)
	dn: DeliveryNote = make_delivery_note(str(so.name))
	if qty:
		dn.items[0].qty = qty
	dn.insert()
	dn.submit()
	return dn


def invoice(dn: "DeliveryNote") -> "SalesInvoice":
	si: SalesInvoice = make_sales_invoice(str(dn.name))
	si.insert()
	si.submit()
	return si


def request(so: "SalesOrder", qty: float, status: str = "Requested") -> "WebshopReturnRequest":
	doc = new_request(so, [{"sales_order_item": so.items[0].name, "qty": qty}]).insert()
	steps: dict[str, list[Literal["Approved", "Received"]]] = {
		"Approved": ["Approved"],
		"Received": ["Approved", "Received"],
	}
	for step in steps.get(status, []):
		doc.status = step
		doc.save()
	return doc


def new_request(so: "SalesOrder", items: list[dict[str, object]], **fields: object) -> "WebshopReturnRequest":
	"""An unsaved return request of ``so`` asking for ``items``."""
	doc = frappe.get_doc({"doctype": REQUEST, "sales_order": so.name, "items": items, **fields})
	return cast("WebshopReturnRequest", doc)


@dataclass
class FakeLine:
	"""A return document's line, as ``take_back`` reads and sets it."""

	so_detail: str | None
	qty: float
	conversion_factor: float
	stock_qty: float = 0.0
	idx: int = 0


@dataclass
class FakeReturn:
	"""A return document's items, as ``take_back`` reads and sets them."""

	items: list[ReturnLine]

	def set(self, key: str, value: list[ReturnLine]) -> None:
		setattr(self, key, value)


def stock() -> float:
	actual = frappe.db.get_value("Bin", {"item_code": ITEM, "warehouse": WAREHOUSE}, "actual_qty")
	return flt(cast("float | None", actual))


class TestReturns(FrappeTestCase):
	def setUp(self) -> None:
		frappe.set_user("Administrator")

	def tearDown(self) -> None:
		frappe.set_user("Administrator")
		frappe.db.rollback()
		frappe.local.response.pop("type", None)
		frappe.local.response.pop("location", None)

	def test_only_delivered_goods_can_be_returned(self) -> None:
		so = order()
		self.assertEqual(returns.returnable_lines(str(so.name)), [])
		deliver(so, 4)
		(line,) = returns.returnable_lines(str(so.name))
		self.assertEqual((line.name, line.returnable), (so.items[0].name, 4))

	def test_requests_take_from_what_is_left(self) -> None:
		so = order()
		deliver(so)
		first = request(so, 4)
		self.assertEqual(returns.returnable_lines(str(so.name))[0].returnable, 6)
		self.assertEqual(returns.returnable_lines(str(so.name), exclude=str(first.name))[0].returnable, 10)
		first.status = "Rejected"
		first.save()
		(line,) = returns.returnable_lines(str(so.name))
		self.assertEqual(line.returnable, 10, "a rejected request asks nothing")

	def test_a_draft_order_has_nothing_to_return(self) -> None:
		so: SalesOrder = make_sales_order(item_code=ITEM, qty=1, do_not_submit=True)
		self.assertEqual(returns.returnable_lines(str(so.name)), [])

	def test_lines_are_checked(self) -> None:
		so = order()
		deliver(so)
		with self.assertRaises(frappe.ValidationError):
			request(so, 11)
		with self.assertRaises(frappe.ValidationError):
			request(so, 0)
		other = order()
		with self.assertRaises(frappe.ValidationError):
			new_request(so, [{"sales_order_item": other.items[0].name, "qty": 1}]).insert()
		line: dict[str, object] = {"sales_order_item": so.items[0].name, "qty": 1}
		with self.assertRaises(frappe.ValidationError):
			new_request(so, [line, line]).insert()
		doc = request(so, 3)
		self.assertEqual((doc.items[0].item_code, doc.items[0].rate), (ITEM, 100))

	def test_the_status_flow(self) -> None:
		so = order()
		deliver(so)
		with self.assertRaises(frappe.ValidationError):
			new_request(so, [{"sales_order_item": so.items[0].name, "qty": 1}], status="Approved").insert()
		doc = request(so, 1)
		doc.status = "Refunded"
		with self.assertRaises(frappe.ValidationError):
			doc.save()
		doc.reload()
		doc.status = "Approved"
		doc.save()
		doc.items[0].qty = 2
		with self.assertRaises(frappe.ValidationError, msg="lines are fixed once approved"):
			doc.save()

	def test_received_restocks_and_refunded_credits(self) -> None:
		so = order()
		dn = deliver(so)
		si = invoice(dn)
		doc = request(so, 3, "Approved")
		before = stock()
		doc.status = "Received"
		doc.save()
		(returned,) = (doc.return_delivery_notes or "").split("\n")
		ret = frappe.get_doc("Delivery Note", returned)
		self.assertEqual((ret.is_return, ret.return_against, ret.docstatus), (1, dn.name, 1))
		self.assertEqual(ret.items[0].qty, -3)
		self.assertEqual(stock(), before + 3)
		doc.status = "Refunded"
		doc.save()
		(credit,) = (doc.credit_notes or "").split("\n")
		note = frappe.get_doc("Sales Invoice", credit)
		self.assertEqual((note.is_return, note.return_against, note.update_stock), (1, si.name, 0))
		self.assertEqual(note.items[0].qty, -3)
		self.assertEqual(stock(), before + 3, "the credit note doesn't move stock again")

	def test_the_oldest_delivery_covers_the_return_alone(self) -> None:
		so = order()
		first = deliver(so, 4)
		deliver(so, 6)
		doc = request(so, 3, "Received")
		(returned,) = (doc.return_delivery_notes or "").split("\n")
		self.assertEqual(frappe.db.get_value("Delivery Note", returned, "return_against"), first.name)

	def test_refunded_needs_an_invoice(self) -> None:
		so = order()
		deliver(so)
		doc = request(so, 1, "Received")
		doc.status = "Refunded"
		with self.assertRaises(frappe.ValidationError):
			doc.save()

	def test_take_back_keeps_only_what_is_wanted(self) -> None:
		row = FakeLine(so_detail="a", qty=-5, conversion_factor=2)
		other = FakeLine(so_detail="b", qty=-5, conversion_factor=1)
		ret = FakeReturn([row, other])
		wanted: dict[str, float] = {"a": 7}
		self.assertIs(returns.take_back(ret, wanted), ret)
		self.assertEqual((ret.items, row.qty, row.stock_qty, wanted), ([row], -5, -10, {"a": 2}))
		self.assertIsNone(returns.take_back(FakeReturn([other]), {"a": 1}))

	def test_the_order_page_lists_requests(self) -> None:
		so = order()
		nothing = returns.Returns(requests=[], can_request=False)
		self.assertEqual(returns.webshop_returns("Sales Invoice", "x"), nothing)
		self.assertFalse(returns.webshop_returns("Sales Order", str(so.name)).can_request)
		deliver(so)
		doc = request(so, 2)
		listed = returns.webshop_returns("Sales Order", str(so.name))
		self.assertEqual(([r["name"] for r in listed.requests], listed.can_request), ([doc.name], True))


class TestPortal(FrappeTestCase):
	def setUp(self) -> None:
		frappe.set_user("Administrator")
		if not frappe.db.exists("User", USER):
			user = {"doctype": "User", "email": USER, "first_name": "Returns", "send_welcome_email": 0}
			frappe.get_doc(user).insert()

	def tearDown(self) -> None:
		frappe.set_user("Administrator")
		frappe.db.rollback()
		frappe.local.response.pop("type", None)
		frappe.local.response.pop("location", None)
		frappe.local.flags.pop("redirect_location", None)

	def test_only_the_owner_may_ask(self) -> None:
		so = order()
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			portal.own_order(str(so.name))
		frappe.set_user(USER)
		with self.assertRaises(frappe.DoesNotExistError):
			portal.own_order("_Test No Such Order")
		with patch.object(portal.frappe, "has_website_permission", return_value=False):
			with self.assertRaises(frappe.PermissionError):
				portal.own_order(str(so.name))

	def test_the_customer_asks(self) -> None:
		so = order()
		deliver(so)
		line = so.items[0].name
		frappe.set_user(USER)
		with patch.object(portal.frappe, "has_website_permission", return_value=True):
			name = portal.request_return(
				str(so.name), "Too big", **{f"qty_{line}": "2", "qty_unknown": "1", "other": "x"}
			)
		frappe.set_user("Administrator")
		doc = cast("WebshopReturnRequest", frappe.get_doc(REQUEST, name))
		self.assertEqual(
			(doc.status, doc.reason, doc.contact_email, [(r.sales_order_item, r.qty) for r in doc.items]),
			("Requested", "Too big", USER, [(line, 2)]),
		)
		self.assertEqual(frappe.local.response["location"], f"/orders/{so.name}")

	def test_the_request_page(self) -> None:
		page = importlib.import_module("webshop.www.return-request.index")
		so = order()
		deliver(so)
		frappe.set_user("Guest")
		frappe.form_dict.order = cast("str", so.name)
		with self.assertRaises(frappe.Redirect):
			page_context(page, {})
		self.assertIn("redirect-to=", frappe.local.flags.redirect_location)
		frappe.set_user(USER)
		frappe.form_dict.order = cast("str", so.name)  # set_user starts a fresh form_dict
		context: dict[str, object] = {}
		with patch.object(portal.frappe, "has_website_permission", return_value=True):
			page_context(page, context)
		self.assertEqual(
			(cast("SalesOrder", context["order"]).name, len(cast("list[object]", context["lines"]))),
			(so.name, 1),
		)
