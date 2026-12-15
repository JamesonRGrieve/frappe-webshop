# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork: Webshop Shipping Discount Item's schema check and its place as a child table of Pricing Rule. Its behaviour is tested
with the feature that reads it."""

import frappe
from frappe.tests import IntegrationTestCase
from webshop.tests import schema


class TestWebshopShippingDiscountItemSchema(schema.SchemaCase):
	DOCTYPE = "Webshop Shipping Discount Item"


class TestWebshopShippingDiscountItem(IntegrationTestCase):
	def test_is_a_child_table_of_its_parent(self) -> None:
		self.assertTrue(frappe.get_meta("Webshop Shipping Discount Item").istable)
		parents = schema.parent_tables("Webshop Shipping Discount Item")
		self.assertIn(("Pricing Rule", "shipping_discount_items"), parents)
