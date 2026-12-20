# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (discount limits): which Pricing Rules ERPNext's pricing applies to a selling document, as it selects them,
for the limits it doesn't enforce itself (``shipping``, ``rule_limits``).

ERPNext's pricing helpers carry no types; each is called here once, behind a typed function, so the limits read
typed values (``applied_rule_names``)."""

from typing import TYPE_CHECKING, cast

import frappe
from erpnext.accounts.doctype.pricing_rule.utils import (
	filter_pricing_rule_based_on_condition,
	filter_pricing_rules_for_qty_amount,
	get_applied_pricing_rules,
	get_other_conditions,
)

if TYPE_CHECKING:
	from collections.abc import Mapping, Sequence

	from frappe.database.database import Row
	from frappe.model.document import Document
	from webshop.webshop.discounts.fields import LimitedPricingRule, SellingDocument, SellingLine


def transaction_rules(doc: SellingDocument, condition: str) -> list[str]:
	"""The enabled transaction rules matching ``condition`` (SQL on `tabPricing Rule`) whose conditions ``doc``
	meets, as ERPNext selects transaction rules (``apply_pricing_rule_on_transaction``)."""
	values: dict[str, object] = {}
	matching = f"`tabPricing Rule`.apply_on = 'Transaction' and {condition}"
	args: Mapping[str, object] = cast("Mapping[str, object]", doc)
	conditions: str = get_other_conditions(matching, values, args)
	found = frappe.db.sql(
		f"select `tabPricing Rule`.* from `tabPricing Rule` where {conditions} and `tabPricing Rule`.disable = 0",
		values,
		as_dict=True,
	)
	by_qty: list[Row] = filter_pricing_rules_for_qty_amount(doc.total_qty, doc.total, found)
	document: Document = cast("Document", doc)
	rules: Sequence[Row] = filter_pricing_rule_based_on_condition(by_qty, document)
	return [str(rule["name"]) for rule in rules]


def pricing_rule(name: str) -> LimitedPricingRule:
	"""The Pricing Rule ``name`` (cached), with the fork's fields."""
	return cast("LimitedPricingRule", frappe.get_cached_doc("Pricing Rule", name))


def applied_rule_names(pricing_rules: str | None) -> list[str]:
	"""The rules a line's or document's ``pricing_rules`` (ERPNext's JSON list of names) names."""
	names: list[str] = get_applied_pricing_rules(pricing_rules)
	return names


def item_rule_names(doc: SellingDocument) -> dict[str, list["SellingLine"]]:
	"""The rules ERPNext applied to ``doc``'s lines (their ``pricing_rules``), each with its lines."""
	found: dict[str, list[SellingLine]] = {}
	for row in doc.items:
		for name in applied_rule_names(row.pricing_rules):
			found.setdefault(name, []).append(row)
	return found


def with_its_code(rule: LimitedPricingRule, doc: SellingDocument) -> bool:
	"""A coupon code's rule applies only with one of its codes."""
	if not rule.coupon_code_based:
		return True
	code = doc.coupon_code
	return bool(code) and frappe.db.get_value("Coupon Code", code, "pricing_rule") == rule.name
