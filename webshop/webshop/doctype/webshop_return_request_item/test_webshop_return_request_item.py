# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork: Webshop Return Request Item's schema check and its place as a child table of Webshop Return Request. Its
behaviour is tested with the feature (``returns.test_returns``)."""

import frappe
from frappe.tests import IntegrationTestCase
from webshop.tests import schema


class TestWebshopReturnRequestItemSchema(schema.SchemaCase):
	DOCTYPE = "Webshop Return Request Item"


class TestWebshopReturnRequestItem(IntegrationTestCase):
	def test_is_a_child_table_of_its_parent(self) -> None:
		self.assertTrue(frappe.get_meta("Webshop Return Request Item").istable)
		field = frappe.get_meta("Webshop Return Request").get_field("items")
		assert field is not None
		self.assertEqual((field.fieldtype, field.options), ("Table", "Webshop Return Request Item"))
