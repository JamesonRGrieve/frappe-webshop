# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (shipment tracking, issue #14): the submitted Shipments of a Sales Order, Sales Invoice or Delivery Note.

A Shipment lists the Delivery Notes it carries (child Shipment Delivery Note); a Delivery Note's lines name the Sales
Order they deliver (``against_sales_order``), and a Sales Invoice's lines the order and Delivery Note they bill. No
new doctype: carrier, service, tracking number (``awb_number``), link and status are the Shipment's own fields."""

import frappe

SHIPMENT_FIELDS = (
	"name",
	"carrier",
	"carrier_service",
	"awb_number",
	"tracking_url",
	"tracking_status",
	"pickup_date",
)


def order_delivery_notes(sales_orders):
	"""The submitted Delivery Notes delivering any of ``sales_orders``."""
	if not sales_orders:
		return []
	return frappe.get_all(
		"Delivery Note Item",
		filters={"against_sales_order": ["in", list(sales_orders)], "docstatus": 1},
		pluck="parent",
		distinct=True,
	)


def document_delivery_notes(doctype, name):
	"""The submitted Delivery Notes behind ``doctype`` ``name`` (a Sales Order, Sales Invoice or Delivery Note)."""
	if doctype == "Delivery Note":
		return [name]
	if doctype == "Sales Order":
		return order_delivery_notes([name])
	if doctype == "Sales Invoice":
		lines = frappe.get_all(
			"Sales Invoice Item", filters={"parent": name}, fields=["sales_order", "delivery_note"]
		)
		billed = {line.delivery_note for line in lines if line.delivery_note}
		orders = {line.sales_order for line in lines if line.sales_order}
		return sorted(billed | set(order_delivery_notes(orders)))
	return []


def document_shipments(doctype, name):
	"""The submitted Shipments carrying ``doctype`` ``name``'s goods, oldest pickup first: carrier, service,
	tracking number and link, and status."""
	notes = document_delivery_notes(doctype, name)
	if not notes:
		return []
	shipments = frappe.get_all(
		"Shipment Delivery Note",
		filters={"delivery_note": ["in", notes], "parenttype": "Shipment"},
		pluck="parent",
		distinct=True,
	)
	if not shipments:
		return []
	return frappe.get_all(
		"Shipment",
		filters={"name": ["in", shipments], "docstatus": 1},
		fields=list(SHIPMENT_FIELDS),
		order_by="pickup_date asc, name asc",
	)


def webshop_shipments(doctype, name):
	"""Jinja method for order and delivery emails: ``{% for s in webshop_shipments(doc.doctype, doc.name) %}``.
	Read with the system's permissions, as the email is rendered for the customer of a document already chosen."""
	return document_shipments(doctype, name)
