# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork: Webshop Product Option Value's schema check and its place as a child table of Webshop Product Option."""

import frappe
from frappe.tests import IntegrationTestCase
from webshop.tests import schema


class TestWebshopProductOptionValueSchema(schema.SchemaCase):
	DOCTYPE = "Webshop Product Option Value"


class TestWebshopProductOptionValue(IntegrationTestCase):
	def test_is_a_child_table_of_its_parent(self) -> None:
		self.assertTrue(frappe.get_meta("Webshop Product Option Value").istable)
		field = frappe.get_meta("Webshop Product Option").get_field("values")
		assert field is not None
		self.assertEqual((field.fieldtype, field.options), ("Table", "Webshop Product Option Value"))
