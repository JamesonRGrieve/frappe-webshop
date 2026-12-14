# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork: Webshop Shipping Discount Zone's schema check and its place as a child table of Pricing Rule. Its behaviour is tested
with the feature that reads it."""

import frappe
from frappe.tests import IntegrationTestCase

from webshop.tests import schema


class TestWebshopShippingDiscountZoneSchema(schema.SchemaCase):
	DOCTYPE = "Webshop Shipping Discount Zone"


class TestWebshopShippingDiscountZone(IntegrationTestCase):
	def test_is_a_child_table_of_its_parent(self) -> None:
		self.assertTrue(frappe.get_meta("Webshop Shipping Discount Zone").istable)
		parents = {(row.parent, row.fieldname) for row in table_fields("Webshop Shipping Discount Zone")}
		self.assertIn(("Pricing Rule", "shipping_discount_zones"), parents)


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
