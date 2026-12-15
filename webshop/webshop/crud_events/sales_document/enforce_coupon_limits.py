# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (coupon limits): Quotation, Sales Order and Sales Invoice ``validate`` — the document's coupon code must be
one its customer may use (``webshop.webshop.discounts.coupon_limits``)."""

from typing import TYPE_CHECKING, cast

from webshop.webshop.discounts.coupon_limits import enforce

if TYPE_CHECKING:
	from frappe.model.document import Document
	from webshop.webshop.discounts.fields import SellingDocument


def execute(doc: "Document", _method: str | None = None) -> None:
	selling: SellingDocument = cast("SellingDocument", doc)
	enforce(selling)
