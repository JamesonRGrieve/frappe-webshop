# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (discount conditions, issue #1): when, where and with what a Pricing Rule applies, beyond ERPNext's own
conditions, so mirrored discounts keep their source's terms.

- ``shared_use_limit``: how many times the rule may be had by every customer together (a coupon rule: uses of any
  of its codes; an automatic rule: documents it was applied to), counted as ``coupon_limits`` counts uses.
- ``discount_schedule``: only in these windows (a weekday or every day, and hours) on the document's date; dated
  today, at the current time too.
- ``required_shipping_rules`` / ``required_shipping_zones``: only on a document shipped by one of these Shipping
  Rules, or to one of these destinations.
- ``exclusive_discount``: when it applies, no other rule does (of several such, the one of highest priority);
  ``stop_further_rules``: rules of lower priority don't (Magento's "discard subsequent rules").
- ``excluded_items``: never these items or item groups; a transaction rule's discount is then of the other lines.

A coupon rule that fails a condition refuses its code (the cart too); an automatic one is taken off the document
(as ``rule_limits`` takes off an ineligible rule). Enforced on validate of Quotation, Sales Order and Sales Invoice,
after ERPNext's pricing and before the rule limits (``rule_limits``), which then limit what is left."""

import datetime
from typing import TYPE_CHECKING, cast

import frappe
from frappe import _
from frappe.utils.data import cint, flt, get_time, getdate, now_datetime, nowdate
from webshop.webshop.discounts.applied import item_rule_names, pricing_rule, transaction_rules, with_its_code
from webshop.webshop.discounts.coupon_limits import (
	CouponLimitReachedError,
	CouponNotEligibleError,
	customer_uses,
	orders_with_rule,
	rule_uses,
	source_orders,
)
from webshop.webshop.discounts.fields import WEEKDAYS
from webshop.webshop.discounts.rule_limits import (
	PRICE,
	cap_transaction_discount,
	forget,
	gave,
	remove,
	round_down,
)
from webshop.webshop.discounts.shipping import ShippingItems, ships_to

if TYPE_CHECKING:
	from webshop.webshop.discounts.fields import LimitedPricingRule, SellingDocument, SellingLine
	from webshop.webshop.doctype.webshop_discount_schedule.webshop_discount_schedule import (
		WebshopDiscountSchedule,
	)

# A rule ERPNext applied: on items with its lines, or (None) a transaction rule that gave the document its discount.
type Applied = tuple["LimitedPricingRule", list["SellingLine"] | None]


def has_conditions(rule: "LimitedPricingRule") -> bool:
	return bool(
		rule.shared_use_limit
		or rule.exclusive_discount
		or rule.stop_further_rules
		or rule.excluded_items
		or rule.discount_schedule
		or rule.required_shipping_rules
		or rule.required_shipping_zones
	)


def enforce(doc: "SellingDocument") -> None:
	"""Takes off ``doc`` (or refuses the code of) the rules whose conditions it doesn't meet, and their discount off
	excluded lines."""
	if doc.get("is_return") or doc.get("ignore_pricing_rule"):
		return
	applied = applied_rules(doc)
	if not any(has_conditions(rule) for rule, _rows in applied):
		return
	kept: list[Applied] = []
	changed = False
	for rule, rows in applied:
		if failed := unmet(rule, doc):
			reason, error = failed
			refuse_code(rule, doc, reason, error)
			take_off(rule, rows, doc)
			changed = True
		else:
			kept.append((rule, rows))
	dropped = not_combined(kept)
	for rule, rows in dropped:
		refuse_code(rule, doc, _("it can't be combined with the other discounts"), CouponNotEligibleError)
		take_off(rule, rows, doc)
		changed = True
	for rule, rows in (entry for entry in kept if not any(entry is gone for gone in dropped)):
		if rule.excluded_items:
			changed = exclude(rule, rows, doc) or changed
	if changed:
		doc.calculate_taxes_and_totals()
		if doc.get("payment_schedule"):
			doc.validate_all_documents_schedule()


def applied_rules(doc: "SellingDocument") -> list[Applied]:
	"""The rules ERPNext applied to ``doc``: (rule, its lines) for a rule on items, (rule, None) for a transaction
	rule that gave the document its discount."""
	found: list[Applied] = []
	for name, rows in item_rule_names(doc).items():
		if not frappe.db.exists("Pricing Rule", name):
			continue
		rule = pricing_rule(name)
		if not (rule.apply_on == "Transaction" and rule.price_or_product_discount == PRICE):
			found.append((rule, rows))
	for name in transaction_rules(doc, f"`tabPricing Rule`.price_or_product_discount = '{PRICE}'"):
		rule = pricing_rule(name)
		if with_its_code(rule, doc) and gave(rule, doc):
			found.append((rule, None))
	return found


def unmet(rule: "LimitedPricingRule", doc: "SellingDocument") -> tuple[str, type[Exception]] | None:
	"""The first condition of ``rule`` that ``doc`` doesn't meet, as (reason, error class), or None."""
	if not in_schedule(rule, doc):
		return _("it isn't valid at this time"), CouponNotEligibleError
	shipping_rules = {row.shipping_rule for row in rule.required_shipping_rules}
	if shipping_rules and doc.shipping_rule not in shipping_rules:
		return _("it is only for certain shipping methods"), CouponNotEligibleError
	zones = rule.required_shipping_zones
	if zones and not ships_to(zones, doc):
		return _("it is only for certain destinations"), CouponNotEligibleError
	limit = cint(rule.shared_use_limit)
	if limit and shared_uses(rule, doc) >= limit:
		return _("it has been used as many times as it may be"), CouponLimitReachedError
	return None


def in_schedule(rule: "LimitedPricingRule", doc: "SellingDocument") -> bool:
	"""Whether ``doc``'s date (and, dated today, the current time) is in one of ``rule``'s windows; no windows:
	always."""
	windows = rule.discount_schedule
	if not windows:
		return True
	dated = doc.get("transaction_date") or doc.get("posting_date") or nowdate()
	date = cast("datetime.date", getdate(cast("str | datetime.date", dated)))
	at = now_datetime().time() if date == getdate(nowdate()) else None
	return any(in_window(window, date, at) for window in windows)


def in_window(window: "WebshopDiscountSchedule", date: datetime.date, at: datetime.time | None) -> bool:
	"""Whether ``date`` is ``window``'s weekday (empty: any) and ``at`` (None: any time) within its hours. A window
	whose end is before its start runs past midnight."""
	if window.weekday and window.weekday != WEEKDAYS[date.weekday()]:
		return False
	if at is None:
		return True
	start = get_time(window.from_time) if window.from_time else datetime.time(0)
	if not window.to_time:
		return at >= start
	end = get_time(window.to_time)
	return start <= at < end if start <= end else (at >= start or at < end)


def shared_uses(rule: "LimitedPricingRule", doc: "SellingDocument") -> int:
	"""How many times every customer together has had ``rule``, not counting ``doc``; an invoice made from an order
	that had it is that order's use. On submit the rule is locked first, so two documents can't both take its last
	use."""
	name = str(rule.name)
	if rule.coupon_code_based:
		codes = frappe.get_all("Coupon Code", filters={"pricing_rule": name}, pluck="name")
		if source_orders(doc, codes):
			return 0
	else:
		codes = None
		if source_orders(doc, counted=lambda orders: orders_with_rule(orders, name)):
			return 0
	if getattr(doc, "_action", None) == "submit":
		frappe.db.get_value("Pricing Rule", name, "name", for_update=True)
	if codes is not None:
		return customer_uses(None, codes, exclude=doc)
	return rule_uses(None, name, exclude=doc)


def not_combined(kept: list[Applied]) -> list[Applied]:
	"""Of the applied ``kept`` rules, those another one's combination setting takes off: every other rule beside an
	exclusive one (the exclusive of highest priority wins), or those of lower priority than a rule that stops
	further rules."""
	exclusive = [entry for entry in kept if entry[0].exclusive_discount]
	if exclusive:
		winner = max(exclusive, key=lambda entry: cint(entry[0].priority))
		return [entry for entry in kept if entry is not winner]
	stops = [cint(rule.priority) for rule, _rows in kept if rule.stop_further_rules]
	if not stops:
		return []
	return [entry for entry in kept if cint(entry[0].priority) < max(stops)]


def refuse_code(
	rule: "LimitedPricingRule", doc: "SellingDocument", reason: str, error: type[Exception]
) -> None:
	"""A coupon code's rule ``doc`` doesn't meet the conditions of refuses the code."""
	if rule.coupon_code_based:
		frappe.throw(
			_("Coupon code {0} can't be used: {1}.").format(frappe.bold(doc.coupon_code or ""), reason),
			error,
			title=_("Coupon Not Applicable"),
		)


def take_off(rule: "LimitedPricingRule", rows: list["SellingLine"] | None, doc: "SellingDocument") -> None:
	"""Takes ``rule`` off ``doc``: off its lines (``rows``), or its transaction discount (``rows`` None)."""
	if rows is None:
		doc.additional_discount_percentage = 0
		doc.discount_amount = 0
	else:
		remove(rule, rows, doc)
	forget(rule, doc)


def exclude(rule: "LimitedPricingRule", rows: list["SellingLine"] | None, doc: "SellingDocument") -> bool:
	"""Takes ``rule``'s discount off its excluded lines: a rule on items, off those lines; a transaction rule, its
	discount is then of the other lines only (its percentage of them, or its amount at most their amount), under its
	discount limits. Whether anything changed."""
	excluded = ShippingItems(rule.excluded_items)
	if rows is not None:
		hit = [row for row in rows if not row.is_free_item and excluded.includes(row.item_code)]
		if hit:
			remove(rule, hit, doc)
		return bool(hit)
	lines = [row for row in doc.items if not row.is_free_item]
	base = sum(flt(row.amount) for row in lines if not excluded.includes(row.item_code))
	if rule.rate_or_discount == "Discount Percentage":
		allowed = flt(rule.discount_percentage) * base / 100
	else:
		allowed = min(flt(rule.discount_amount), base)
	precision = doc.precision("discount_amount")
	allowed = round_down(allowed, precision)
	changed = allowed < flt(doc.discount_amount, precision)
	if changed:
		doc.additional_discount_percentage = 0
		doc.discount_amount = allowed
	return cap_transaction_discount(rule, doc) or changed
