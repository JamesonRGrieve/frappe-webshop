# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork: Webshop Composite Choice's schema check and its place as Website Item's Composite Choices. Its use is
tested with the feature (``composites.test_composites``)."""

import frappe
from frappe.tests import IntegrationTestCase
from webshop.tests import schema


class TestWebshopCompositeChoiceSchema(schema.SchemaCase):
	DOCTYPE = "Webshop Composite Choice"


class TestWebshopCompositeChoice(IntegrationTestCase):
	def test_is_a_child_table_of_its_parent(self) -> None:
		self.assertTrue(frappe.get_meta("Webshop Composite Choice").istable)
		field = frappe.get_meta("Website Item").get_field("composite_choices")
		assert field is not None
		self.assertEqual((field.fieldtype, field.options), ("Table", "Webshop Composite Choice"))
