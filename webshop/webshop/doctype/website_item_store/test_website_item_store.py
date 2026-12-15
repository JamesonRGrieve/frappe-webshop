# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork: Website Item Store's schema check and its place as a child table of Website Item. Its behaviour is tested
with the feature that reads it."""

import frappe
from frappe.tests import IntegrationTestCase
from webshop.tests import schema


class TestWebsiteItemStoreSchema(schema.SchemaCase):
	DOCTYPE = "Website Item Store"


class TestWebsiteItemStore(IntegrationTestCase):
	def test_is_a_child_table_of_its_parent(self) -> None:
		self.assertTrue(frappe.get_meta("Website Item Store").istable)
		parents = schema.parent_tables("Website Item Store")
		self.assertIn(("Website Item", "additional_stores"), parents)
