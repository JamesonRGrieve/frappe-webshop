# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (shipping discounts): a discount's benefit on a Shipping Rule's charge.

A Pricing Rule may give a shipping discount (``shipping_discount``): free shipping, a percentage off it or an amount
off it (``shipping_discount_value``, in the rule's currency); at most ``shipping_discount_cap``; only when the charge
is at most ``max_shipping_charge``. It may be limited to some Shipping Rules (``shipping_discount_rules``),
destinations (``shipping_discount_zones``: a country, or a state of it, of the shipping address) and items
(``shipping_discount_items``: items and their variants, item groups and their subgroups). Limited to items, only
the part of the charge they bring is discounted: the charge less what the same Shipping Rule charges for the
document's other items alone.

A rule gives its shipping discount to a selling document exactly when ERPNext's pricing applies the rule to it: an
item rule ERPNext applied to one of its items, or a transaction rule whose conditions the document meets (company,
customer, groups and territory, dates, quantity and amount, dynamic condition: ERPNext's own checks, reused). A
coupon code's rule only with that code, and only in the rule's currency. Of several, the largest discount is given;
they never add up.

``WebshopShippingRule`` writes the Shipping Rule's charge row already discounted, so every total carries it: the
webshop cart's, and every Quotation, Sales Order and Sales Invoice."""

from collections.abc import Iterable
from typing import TYPE_CHECKING, cast

import frappe
from frappe.utils.data import flt
from frappe.utils.nestedset import get_descendants_of
from webshop.webshop.discounts.applied import item_rule_names, pricing_rule, transaction_rules, with_its_code
from webshop.webshop.discounts.fields import AMOUNT, FREE_SHIPPING, PERCENTAGE

if TYPE_CHECKING:
	from typing import Protocol

	from webshop.webshop.discounts.fields import LimitedPricingRule, SellingDocument, SellingLine
	from webshop.webshop.doctype.webshop_discount_item.webshop_discount_item import WebshopDiscountItem
	from webshop.webshop.doctype.webshop_shipping_discount_item.webshop_shipping_discount_item import (
		WebshopShippingDiscountItem,
	)
	from webshop.webshop.doctype.webshop_shipping_discount_zone.webshop_shipping_discount_zone import (
		WebshopShippingDiscountZone,
	)

	class ChargingRule(Protocol):
		"""A Shipping Rule, as its charge is worked out here."""

		@property
		def name(self) -> str | None: ...

		@property
		def shipping_rule_type(self) -> str: ...

		@property
		def calculate_based_on(self) -> str: ...

		@property
		def shipping_amount(self) -> float: ...

		def get_shipping_amount_from_rules(self, value: float, /) -> float: ...


SHIPPING_DISCOUNT_SET = "ifnull(`tabPricing Rule`.shipping_discount, '') != ''"
# Shipping Rule.apply converts its charge to the document's currency at this precision; so does charge_without.
CONVERTED_PRECISION = 2
# Calculation bases whose charge for part of a document only the app adding them can work out
# (erpnext-shipping's Table Rate and Carrier Rate). That app registers the hook below (FDM ruling,
# 2026-12-15): a dotted path to ``(shipping_rule, doc, lines) -> amount``, in the company's currency
# as ``get_shipping_amount_from_rules`` gives it. Webshop never imports that app.
CHARGE_FOR_LINES_HOOK = "shipping_rule_charge_for_lines"
HOOKED_BASES = ("Table Rate", "Carrier Rate")


def discounted_charge(shipping_rule: "ChargingRule", doc: SellingDocument, charge: float) -> float:
	"""``charge`` (``shipping_rule``'s, in ``doc``'s currency) less the largest shipping discount that applies."""
	if shipping_rule.shipping_rule_type != "Selling" or flt(charge) <= 0:
		return charge
	discounts = [discount_off(rule, shipping_rule, doc, flt(charge)) for rule in applicable_rules(doc)]
	best = max(discounts, default=0.0)
	if not best:
		return charge
	return flt(charge - best, frappe.get_precision("Sales Taxes and Charges", "tax_amount"))


def applicable_rules(doc: SellingDocument) -> list["LimitedPricingRule"]:
	"""The enabled Pricing Rules with a shipping discount ERPNext's pricing applies to ``doc``."""
	if not frappe.db.exists("Pricing Rule", {"shipping_discount": ["is", "set"], "disable": 0}):
		return []
	names = [*item_rule_names(doc), *transaction_rules(doc, SHIPPING_DISCOUNT_SET)]
	rules = [pricing_rule(name) for name in dict.fromkeys(names)]
	return [
		rule
		for rule in rules
		if rule.shipping_discount
		and not rule.disable
		and (not rule.currency or rule.currency == doc.currency)
		and with_its_code(rule, doc)
	]


def discount_off(
	rule: LimitedPricingRule, shipping_rule: "ChargingRule", doc: SellingDocument, charge: float
) -> float:
	"""What ``rule`` takes off ``shipping_rule``'s ``charge`` on ``doc``: nothing outside its limits."""
	limited_to = {row.shipping_rule for row in rule.shipping_discount_rules}
	if limited_to and shipping_rule.name not in limited_to:
		return 0.0
	if rule.shipping_discount_zones and not ships_to(rule.shipping_discount_zones, doc):
		return 0.0
	if rule.max_shipping_charge and charge > flt(rule.max_shipping_charge):
		return 0.0
	share = charge
	if rule.shipping_discount_items:
		share = charge - charge_without(shipping_rule, doc, ShippingItems(rule.shipping_discount_items))
	if share <= 0:
		return 0.0
	if rule.shipping_discount == FREE_SHIPPING:
		off = share
	elif rule.shipping_discount == PERCENTAGE:
		off = share * flt(rule.shipping_discount_value) / 100
	elif rule.shipping_discount == AMOUNT:
		off = flt(rule.shipping_discount_value)
	else:
		return 0.0
	if rule.shipping_discount_cap:
		off = min(off, flt(rule.shipping_discount_cap))
	return max(0.0, min(off, share))


def ships_to(zones: "Iterable[WebshopShippingDiscountZone]", doc: SellingDocument) -> bool:
	"""Whether ``doc``'s shipping address is in one of ``zones``. No shipping address: in none."""
	address = doc.get_shipping_address()
	if not address:
		return False
	state = str(address.get("state") or "").strip().lower()
	return any(
		zone.country == address.get("country") and (not zone.state or zone.state.strip().lower() == state)
		for zone in zones
	)


class ShippingItems:
	"""The items a shipping discount is limited to: items (a template: each of its variants too) and item
	groups (with every group under them)."""

	def __init__(self, rows: "Iterable[WebshopShippingDiscountItem | WebshopDiscountItem]") -> None:
		listed = list(rows)
		self.items: set[str] = {row.item_code for row in listed if row.item_code}
		self.groups: set[str] = set()
		for group in {row.item_group for row in listed if row.item_group}:
			self.groups.add(group)
			subgroups: list[str] = get_descendants_of("Item Group", group)
			self.groups.update(subgroups)

	def includes(self, item_code: str | None) -> bool:
		# A quotation's or invoice's line may be free text, with no Item.
		if not item_code:
			return False
		if item_code in self.items:
			return True
		variant_of, group = cast(
			"tuple[str | None, str | None]",
			frappe.get_cached_value("Item", item_code, ["variant_of", "item_group"]),
		)
		return variant_of in self.items or group in self.groups


def charge_without(shipping_rule: "ChargingRule", doc: SellingDocument, items: ShippingItems) -> float:
	"""What ``shipping_rule`` charges ``doc`` for its lines not of ``items``, alone (nothing when none are left),
	in the document's currency, as ``ShippingRule.apply`` charges it."""
	others = [line for line in doc.items if not items.includes(line.item_code)]
	if not others:
		return 0.0
	match shipping_rule.calculate_based_on:
		case "Net Total":
			amount = shipping_rule.get_shipping_amount_from_rules(
				sum(flt(line.base_net_amount) for line in others)
			)
		case "Net Weight":
			amount = shipping_rule.get_shipping_amount_from_rules(
				sum(flt(line.total_weight) for line in others)
			)
		case based_on if based_on in HOOKED_BASES:
			amount = charge_for_lines(shipping_rule, doc, others)
		case _:
			amount = shipping_rule.shipping_amount
	if doc.currency != doc.company_currency:
		amount = flt(amount / doc.conversion_rate, CONVERTED_PRECISION)
	return flt(amount)


def validate_pricing_rule(doc: LimitedPricingRule) -> None:
	"""Pricing Rule ``validate``: a shipping discount's value fits its kind."""
	kind = doc.shipping_discount
	if not kind:
		return
	value = flt(doc.shipping_discount_value)
	if kind == PERCENTAGE and not 0 < value <= 100:
		frappe.throw(frappe._("A shipping discount percentage is more than 0 and at most 100."))
	if kind == AMOUNT and value <= 0:
		frappe.throw(frappe._("A shipping discount amount is more than 0."))
	if kind == FREE_SHIPPING:
		doc.shipping_discount_value = 0


def charge_for_lines(
	shipping_rule: "ChargingRule", doc: SellingDocument, lines: list["SellingLine"]
) -> float:
	"""What ``shipping_rule`` (a Table Rate or Carrier Rate rule) charges for ``lines`` alone,
	through the app's ``shipping_rule_charge_for_lines`` hook. Without the hook the item-limited
	discount is refused: the rule's own ``shipping_amount`` is not its charge on these bases."""
	hooks = frappe.get_hooks(CHARGE_FOR_LINES_HOOK)
	if not hooks or not isinstance(hooks, list):
		frappe.throw(
			frappe._(
				"A shipping discount limited to items can't be worked out on a {0} Shipping Rule ({1}): "
				"no installed app prices part of an order for it. Remove the discount's item limit or "
				"use another Shipping Rule."
			).format(shipping_rule.calculate_based_on, shipping_rule.name)
		)
	return flt(frappe.get_attr(hooks[-1])(shipping_rule, doc, lines))
