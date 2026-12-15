# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (returns, issue #13): the customer's return request form for one of their orders (``?order=``)."""

from typing import Any
from urllib.parse import quote

import frappe
from frappe.sessions import get_csrf_token
from webshop.webshop.returns.portal import QTY_PREFIX, own_order
from webshop.webshop.returns.returns import returnable_lines

no_cache = 1


def get_context(context: dict[str, Any]) -> None:
	if frappe.session.user == "Guest":
		back = quote(f"/return-request?order={quote(frappe.form_dict.order or '')}", safe="")
		frappe.local.flags.redirect_location = f"/login?redirect-to={back}"
		raise frappe.Redirect
	order = own_order(frappe.form_dict.order)
	context["order"] = order
	context["lines"] = returnable_lines(str(order.name))
	context["qty_prefix"] = QTY_PREFIX
	context["csrf_token"] = get_csrf_token()
	context["title"] = frappe._("Return Items")
	context["show_sidebar"] = True
