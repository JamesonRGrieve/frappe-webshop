# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (rule limits): Quotation, Sales Order and Sales Invoice ``validate`` — the Pricing Rules ERPNext applied go
only where their conditions hold (issue #1, ``webshop.webshop.discounts.rule_conditions``), only to customers they
are for, and give no more than their limits (``webshop.webshop.discounts.rule_limits``)."""

from typing import TYPE_CHECKING, cast

from webshop.webshop.discounts import rule_conditions, rule_limits

if TYPE_CHECKING:
	from frappe.model.document import Document
	from webshop.webshop.discounts.fields import SellingDocument


def execute(doc: "Document", _method: str | None = None) -> None:
	selling: SellingDocument = cast("SellingDocument", doc)
	rule_conditions.enforce(selling)
	rule_limits.enforce(selling)
