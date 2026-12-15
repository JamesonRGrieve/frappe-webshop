# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork: Webshop Discount Customer Group's schema check and its place as a child table of Pricing Rule. Its behaviour is tested
with the feature that reads it."""

import frappe
from frappe.tests import IntegrationTestCase
from webshop.tests import schema


class TestWebshopDiscountCustomerGroupSchema(schema.SchemaCase):
	DOCTYPE = "Webshop Discount Customer Group"


class TestWebshopDiscountCustomerGroup(IntegrationTestCase):
	def test_is_a_child_table_of_its_parent(self) -> None:
		self.assertTrue(frappe.get_meta("Webshop Discount Customer Group").istable)
		parents = schema.parent_tables("Webshop Discount Customer Group")
		self.assertIn(("Pricing Rule", "eligible_customer_groups"), parents)
