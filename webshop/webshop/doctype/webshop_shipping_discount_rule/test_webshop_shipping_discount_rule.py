# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork: Webshop Shipping Discount Rule's schema check and its place as a child table of Pricing Rule. Its behaviour is tested
with the feature that reads it."""

import frappe
from frappe.tests import IntegrationTestCase
from webshop.tests import schema


class TestWebshopShippingDiscountRuleSchema(schema.SchemaCase):
	DOCTYPE = "Webshop Shipping Discount Rule"


class TestWebshopShippingDiscountRule(IntegrationTestCase):
	def test_is_a_child_table_of_its_parent(self) -> None:
		self.assertTrue(frappe.get_meta("Webshop Shipping Discount Rule").istable)
		parents = schema.parent_tables("Webshop Shipping Discount Rule")
		self.assertIn(("Pricing Rule", "shipping_discount_rules"), parents)
