# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (pre-orders, issue #7): which items sell as pre-orders now, and the cart lines' flag."""

import frappe

from webshop.webshop.preorders.fields import ALLOW_PREORDER, AVAILABLE_ON, IS_PREORDER
from webshop.webshop.utils.product import get_web_item_qty_in_stock


def preorder_terms(item_code):
	"""``item_code``'s Website Item's (or, for a variant without one, its template's) pre-order settings, or None."""
	for code in (item_code, frappe.get_cached_value("Item", item_code, "variant_of")):
		if code and frappe.db.exists("Website Item", {"item_code": code}):
			return frappe.db.get_value(
				"Website Item", {"item_code": code}, [ALLOW_PREORDER, AVAILABLE_ON], as_dict=True
			)
	return None


def is_preorder(item_code):
	"""Whether ``item_code`` sells as a pre-order now: it allows it and, a stock item, has none in its website
	warehouse."""
	terms = preorder_terms(item_code) if item_code else None
	if not (terms and terms.get(ALLOW_PREORDER)):
		return False
	stock = get_web_item_qty_in_stock(item_code, "website_warehouse")
	return bool(stock.is_stock_item and not stock.in_stock)


def mark_preorder(item, item_code):
	"""Sets ``item``'s ``preorder`` and ``preorder_available_on`` (a product-info dict or a listing row), which the
	product page and cards read."""
	item["preorder"] = is_preorder(item_code)
	item[AVAILABLE_ON] = available_on(item_code) if item["preorder"] else None
	return item


def available_on(item_code):
	"""When ``item_code``'s pre-order is expected, or None."""
	return (preorder_terms(item_code) or {}).get(AVAILABLE_ON)


def flag_preorder_lines(doc, method=None):
	"""A cart Quotation's lines are flagged as pre-orders (with the expected date) while their item sells as one;
	the Sales Order and Sales Invoice made from it carry the flag."""
	if doc.get("order_type") != "Shopping Cart":
		return
	for row in doc.get("items") or []:
		preorder = is_preorder(row.item_code)
		row.set(IS_PREORDER, 1 if preorder else 0)
		row.set(AVAILABLE_ON, available_on(row.item_code) if preorder else None)
