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
		parents = {(row.parent, row.fieldname) for row in table_fields("Webshop Discount Customer Group")}
		self.assertIn(("Pricing Rule", "eligible_customer_groups"), parents)


def table_fields(doctype: str) -> list[frappe._dict]:
	"""Every Table field, standard or custom, whose rows are `doctype`."""
	standard = frappe.get_all(
		"DocField", filters={"fieldtype": "Table", "options": doctype}, fields=["parent", "fieldname"]
	)
	custom = frappe.get_all(
		"Custom Field",
		filters={"fieldtype": "Table", "options": doctype},
		fields=["dt as parent", "fieldname"],
	)
	return [*standard, *custom]
