# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork: Website Item Selling Plan's schema check and its place as Website Item's Selling Plans. Its use is tested
with the feature (``subscriptions.test_subscriptions``)."""

import frappe
from frappe.tests import IntegrationTestCase
from webshop.tests import schema


class TestWebsiteItemSellingPlanSchema(schema.SchemaCase):
	DOCTYPE = "Website Item Selling Plan"


class TestWebsiteItemSellingPlan(IntegrationTestCase):
	def test_is_a_child_table_of_its_parent(self) -> None:
		self.assertTrue(frappe.get_meta("Website Item Selling Plan").istable)
		field = frappe.get_meta("Website Item").get_field("selling_plans")
		assert field is not None
		self.assertEqual((field.fieldtype, field.options), ("Table MultiSelect", "Website Item Selling Plan"))
