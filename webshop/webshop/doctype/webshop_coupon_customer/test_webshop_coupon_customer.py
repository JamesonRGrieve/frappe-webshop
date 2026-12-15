# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork: Webshop Coupon Customer's schema check and its place as a child table of Coupon Code. Its behaviour is tested
with the feature that reads it."""

import frappe
from frappe.tests import IntegrationTestCase
from webshop.tests import schema


class TestWebshopCouponCustomerSchema(schema.SchemaCase):
	DOCTYPE = "Webshop Coupon Customer"


class TestWebshopCouponCustomer(IntegrationTestCase):
	def test_is_a_child_table_of_its_parent(self) -> None:
		self.assertTrue(frappe.get_meta("Webshop Coupon Customer").istable)
		parents = schema.parent_tables("Webshop Coupon Customer")
		self.assertIn(("Coupon Code", "eligible_customers"), parents)
