# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork: Website Item Product Option's schema check and its place as Website Item's Product Options."""

import frappe
from frappe.tests import IntegrationTestCase
from webshop.tests import schema


class TestWebsiteItemProductOptionSchema(schema.SchemaCase):
	DOCTYPE = "Website Item Product Option"


class TestWebsiteItemProductOption(IntegrationTestCase):
	def test_is_a_child_table_of_its_parent(self) -> None:
		self.assertTrue(frappe.get_meta("Website Item Product Option").istable)
		field = frappe.get_meta("Website Item").get_field("product_options")
		assert field is not None
		expected = ("Table MultiSelect", "Website Item Product Option")
		self.assertEqual((field.fieldtype, field.options), expected)
