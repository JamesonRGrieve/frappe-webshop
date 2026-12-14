# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork: Webshop Shipping Discount Rule's schema check and its place as a child table of Pricing Rule. Its behaviour is tested
with the feature that reads it."""

import frappe
from frappe.tests import IntegrationTestCase
from webshop.tests import schema


class TestWebshopShippingDiscountRuleSchema(schema.SchemaCase):
	DOCTYPE = "Webshop Shipping Discount Rule"


class TestWebshopShippingDiscountRule(IntegrationTestCase):
	def test_is_a_child_table_of_its_parent(self) -> None:
		self.assertTrue(frappe.get_meta("Webshop Shipping Discount Rule").istable)
		parents = {(row.parent, row.fieldname) for row in table_fields("Webshop Shipping Discount Rule")}
		self.assertIn(("Pricing Rule", "shipping_discount_rules"), parents)


# A child table is a Table or a Table MultiSelect field (shipping_discount_rules is a Table MultiSelect).
TABLE_TYPES = ["Table", "Table MultiSelect"]


def table_fields(doctype: str) -> list[frappe._dict]:
	"""Every Table or Table MultiSelect field, standard or custom, whose rows are `doctype`."""
	standard = frappe.get_all(
		"DocField",
		filters={"fieldtype": ["in", TABLE_TYPES], "options": doctype},
		fields=["parent", "fieldname"],
	)
	custom = frappe.get_all(
		"Custom Field",
		filters={"fieldtype": ["in", TABLE_TYPES], "options": doctype},
		fields=["dt as parent", "fieldname"],
	)
	return [*standard, *custom]
