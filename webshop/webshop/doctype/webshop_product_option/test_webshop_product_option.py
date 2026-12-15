# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork: Webshop Product Option's schema check and its own validation. Its use is tested with the feature
(``product_options.test_product_options``)."""

import frappe
from frappe.tests import IntegrationTestCase
from webshop.tests import schema


class TestWebshopProductOptionSchema(schema.SchemaCase):
	DOCTYPE = "Webshop Product Option"


class TestWebshopProductOption(IntegrationTestCase):
	def tearDown(self) -> None:
		frappe.db.rollback()

	def make(self, option_type: str, values: list[dict[str, str]]) -> None:
		frappe.get_doc(
			{
				"doctype": "Webshop Product Option",
				"option_name": "_Test Option Check",
				"option_type": option_type,
				"values": values,
			}
		).insert()

	def test_a_select_needs_distinct_choices(self) -> None:
		with self.assertRaises(frappe.ValidationError):
			self.make("Select", [])
		with self.assertRaises(frappe.ValidationError):
			self.make("Select", [{"value": "Red"}, {"value": "Red"}])

	def test_other_types_have_no_choices(self) -> None:
		self.make("Text", [{"value": "Red"}])
		self.assertEqual(frappe.get_doc("Webshop Product Option", "_Test Option Check").get("values"), [])
