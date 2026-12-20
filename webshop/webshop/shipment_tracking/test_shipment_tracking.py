# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shipment tracking (fork, issue #14): which Shipments carry a Sales Order's, Sales Invoice's or Delivery Note's
goods (ERPNext's Shipment, Delivery Note and invoice links, read through a stand-in for the database), and the
order page's and emails' Shipments section."""

from collections.abc import Callable
from typing import cast
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from webshop.webshop.shipment_tracking import tracking
from webshop.webshop.shipment_tracking.tracking import (
	document_delivery_notes,
	document_shipments,
	order_delivery_notes,
	webshop_shipments,
)

SECTION = "webshop/templates/includes/order/shipments.html"
SHIPMENT: dict[str, str | None] = {
	"name": "_T-SHIP-1",
	"carrier": "_T-Carrier",
	"carrier_service": "Express",
	"awb_number": "_T-AWB-42",
	"tracking_url": "https://track.example.com/_T-AWB-42",
	"tracking_status": "In Progress",
	"pickup_date": "2026-12-01",
}


def database(**tables: list[object]) -> Callable[..., list[object]]:
	"""A ``frappe.get_all`` that answers each doctype from ``tables`` (keyed by doctype, spaces as underscores)."""

	def get_all(doctype: str, **_kwargs: object) -> list[object]:
		return tables.get(doctype.replace(" ", "_"), [])

	return get_all


def section(shipments: list[dict[str, str | None]]) -> str:
	"""The order page's Shipments section for ``shipments``."""
	return str(frappe.render_template(SECTION, {"shipments": shipments}))


class TestShipmentTracking(FrappeTestCase):
	def test_a_delivery_note_is_its_own(self) -> None:
		self.assertEqual(document_delivery_notes("Delivery Note", "_T-DN-1"), ["_T-DN-1"])
		self.assertEqual(document_delivery_notes("Quotation", "_T-QTN-1"), [])
		self.assertEqual(order_delivery_notes([]), [])

	def test_an_orders_delivery_notes(self) -> None:
		get_all = database(Delivery_Note_Item=["_T-DN-1"])
		with patch.object(tracking.frappe, "get_all", side_effect=get_all) as rows:
			self.assertEqual(document_delivery_notes("Sales Order", "_T-SO-1"), ["_T-DN-1"])
		self.assertEqual(rows.call_args.kwargs["filters"]["against_sales_order"], ["in", ["_T-SO-1"]])

	def test_an_invoices_delivery_notes_billed_or_of_its_orders(self) -> None:
		lines: list[object] = [
			{"sales_order": "_T-SO-1", "delivery_note": None},
			{"sales_order": None, "delivery_note": "_T-DN-2"},
		]
		get_all = database(Sales_Invoice_Item=lines, Delivery_Note_Item=["_T-DN-1"])
		with patch.object(tracking.frappe, "get_all", side_effect=get_all):
			self.assertEqual(document_delivery_notes("Sales Invoice", "_T-SINV-1"), ["_T-DN-1", "_T-DN-2"])

	def test_the_shipments_carrying_them(self) -> None:
		get_all = database(
			Delivery_Note_Item=["_T-DN-1"], Shipment_Delivery_Note=["_T-SHIP-1"], Shipment=[SHIPMENT]
		)
		with patch.object(tracking.frappe, "get_all", side_effect=get_all):
			self.assertEqual(document_shipments("Sales Order", "_T-SO-1"), [SHIPMENT])
			self.assertEqual(webshop_shipments("Sales Order", "_T-SO-1"), [SHIPMENT])
		with patch.object(tracking.frappe, "get_all", side_effect=database(Delivery_Note_Item=["_T-DN-1"])):
			self.assertEqual(document_shipments("Sales Order", "_T-SO-1"), [], "no shipment yet")
		self.assertEqual(document_shipments("Quotation", "_T-QTN-1"), [], "nothing delivered")

	def test_against_the_real_tables(self) -> None:
		self.assertEqual(document_shipments("Sales Order", "_T-SO-NONE"), [])
		self.assertEqual(document_shipments("Sales Invoice", "_T-SINV-NONE"), [])

	def test_the_order_page_section(self) -> None:
		html = section([SHIPMENT])
		self.assertIn('href="https://track.example.com/_T-AWB-42"', html)
		self.assertIn("_T-AWB-42", html)
		self.assertIn("_T-Carrier", html)
		untracked = {**SHIPMENT, "tracking_url": None, "tracking_status": None, "pickup_date": None}
		html = section([untracked])
		self.assertNotIn("href", html)
		self.assertIn("_T-AWB-42", html)
		self.assertEqual(section([]).strip(), "")

	def test_the_email_method_is_registered(self) -> None:
		self.assertIn(
			"webshop.webshop.shipment_tracking.tracking.webshop_shipments",
			cast("dict[str, list[str]]", frappe.get_hooks("jinja"))["methods"],
		)
