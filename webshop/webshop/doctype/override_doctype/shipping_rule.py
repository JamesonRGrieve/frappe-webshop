# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (shipping discounts): ERPNext's Shipping Rule, its charge row written less the shipping discount the
document's Pricing Rules give (``webshop.webshop.discounts.shipping``)."""

from typing import TYPE_CHECKING, cast

from erpnext.accounts.doctype.shipping_rule.shipping_rule import ShippingRule
from frappe.model.document import Document
from webshop.webshop.discounts.shipping import discounted_charge

if TYPE_CHECKING:
	from webshop.webshop.discounts.fields import SellingDocument
	from webshop.webshop.discounts.shipping import ChargingRule


class WebshopShippingRule(ShippingRule):
	def add_shipping_rule_to_tax_table(self, doc: Document, shipping_amount: float) -> None:
		rule: ChargingRule = cast("ChargingRule", self)
		selling: SellingDocument = cast("SellingDocument", doc)
		charge = discounted_charge(rule, selling, shipping_amount)
		super().add_shipping_rule_to_tax_table(doc, charge)
