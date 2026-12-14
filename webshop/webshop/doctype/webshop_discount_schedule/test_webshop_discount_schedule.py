# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork: Webshop Discount Schedule's schema check and its place as a child table of Pricing Rule. Its behaviour is
tested with the feature that reads it (``discounts.test_rule_conditions``)."""

import frappe
from frappe.tests import IntegrationTestCase
from webshop.tests import schema


class TestWebshopDiscountScheduleSchema(schema.SchemaCase):
	DOCTYPE = "Webshop Discount Schedule"


class TestWebshopDiscountSchedule(IntegrationTestCase):
	def test_is_a_child_table_of_its_parent(self) -> None:
		self.assertTrue(frappe.get_meta("Webshop Discount Schedule").istable)
		parents = set(
			frappe.get_all(
				"Custom Field",
				filters={"fieldtype": "Table", "options": "Webshop Discount Schedule"},
				pluck="dt",
			)
		)
		self.assertIn("Pricing Rule", parents)
