# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (rule limits, card 407): who a Pricing Rule is for beyond ERPNext's one customer or customer group, and how
much of it a document gets.

Eligibility: ``eligible_customers`` and ``eligible_customer_groups`` (together a segment: a customer listed, or of
a listed group or a group under one), ``excluded_customer_groups``, ``new_customers_only`` and
``minimum_customer_orders`` (orders as ``coupon_limits`` counts uses: submitted Sales Orders, and submitted Sales
and POS Invoices not made from one; the order an invoice was made from is that purchase, not an earlier one), and an
automatic rule's ``maximum_use_per_customer`` (issue #2: the documents ERPNext applied it to, ``rule_uses``; a coupon
rule's limit counts its codes instead). A document
without a customer is for no one. A coupon code's rule the customer isn't eligible for refuses the code (the cart
too); an automatic one is taken off the document: its discount off its lines (any other rule on them reapplied),
the free items it gave, or the transaction discount it set. A line may then miss a lower-priority rule ERPNext
would have chosen instead: less off, never more. A Promotional Scheme's eligibility and per-customer limit (issue
#5) are copied onto the rules it makes (``copy_scheme_limits``); its limit counts documents any of them was applied to.

How much: ``maximum_discounted_qty`` units (the cheapest or dearest first, or so many of each line) get the
discount (issue #6: a transaction percentage rule's discount is its percentage of those units, and a product rule
gives at most that many free units); ``spread_discount_amount`` is taken off once, spread across the rule's lines in proportion
to their amounts (at most their amount); ``fixed_price_set_qty`` units (the cheapest or dearest first, once or as
many sets as there are) cost ``fixed_price_set_price`` together; ``maximum_discount_amount`` caps what the rule takes
off a document (a transaction rule: its discount). A spread amount or fixed-price sets replace the rule's own
discount, which is kept at nothing (ERPNext would take it off each unit, and refuse a document it takes below
nothing before this runs). A line's discount is then written per unit, rounded down, so a document never gets more
than the rule gives.

Enforced on validate of Quotation (the webshop cart's too), Sales Order and Sales Invoice, after ERPNext's pricing,
which re-prices the document on every validate; the totals (and payment schedule) are then recalculated."""

import math
from typing import TYPE_CHECKING, NoReturn, cast

import frappe
from erpnext.accounts.doctype.pricing_rule.pricing_rule import apply_price_discount_rule
from frappe import _
from frappe.utils.data import cint, flt
from frappe.utils.nestedset import get_ancestors_of
from webshop.webshop.discounts.applied import (
	applied_rule_names,
	item_rule_names,
	pricing_rule,
	transaction_rules,
	with_its_code,
)
from webshop.webshop.discounts.coupon_limits import (
	CouponNotEligibleError,
	customer_uses,
	document_customer,
	orders_with_rule,
	rule_uses,
	source_orders,
)
from webshop.webshop.discounts.fields import DEAREST_FIRST, EACH_LINE, UNIT_ORDERS

if TYPE_CHECKING:
	from frappe.model.document import Document
	from webshop.webshop.discounts.fields import (
		LimitedPricingRule,
		LimitedPromotionalScheme,
		SellingDocument,
		SellingLine,
	)

# A Promotional Scheme's eligibility and limit, copied onto its rules (issue #5): fields, and tables by row link.
SCHEME_FIELDS = ("new_customers_only", "minimum_customer_orders", "maximum_use_per_customer")
SCHEME_TABLES = {
	"eligible_customers": "customer",
	"eligible_customer_groups": "customer_group",
	"excluded_customer_groups": "customer_group",
}
PRICE = "Price"
# Rounding a line's discount per unit down: a float a hair under a whole cent is that cent.
ROUNDING_TOLERANCE = 1e-9


def has_eligibility(rule: LimitedPricingRule) -> bool:
	return bool(
		rule.eligible_customers
		or rule.eligible_customer_groups
		or rule.excluded_customer_groups
		or rule.new_customers_only
		or rule.minimum_customer_orders
		or automatic_limit(rule)
	)


def automatic_limit(rule: LimitedPricingRule) -> int:
	"""An automatic rule's ``maximum_use_per_customer`` (issue #2); a coupon rule's counts its codes' uses instead
	(``coupon_limits``)."""
	return 0 if rule.coupon_code_based else cint(rule.maximum_use_per_customer)


def has_allotment(rule: LimitedPricingRule) -> bool:
	return bool(
		flt(rule.maximum_discount_amount)
		or rule.spread_discount_amount
		or rule.maximum_discounted_qty
		or rule.fixed_price_set_qty
	)


def enforce(doc: SellingDocument) -> None:
	"""Applies the eligibility and limits of the rules ERPNext applied to ``doc``."""
	if doc.get("is_return") or doc.get("ignore_pricing_rule"):
		return
	customer = document_customer(doc)
	changed = False
	for name, rows in item_rule_names(doc).items():
		if not frappe.db.exists("Pricing Rule", name):
			continue
		rule = pricing_rule(name)
		if rule.apply_on == "Transaction" and rule.price_or_product_discount == PRICE:
			continue
		if not is_eligible(rule, doc, customer):
			refuse_code(rule, doc)
			remove(rule, rows, doc)
			forget(rule, doc)
			changed = True
		elif rule.price_or_product_discount == PRICE and has_allotment(rule):
			changed = allot(rule, rows) or changed
		elif rule.price_or_product_discount != PRICE and flt(rule.maximum_discounted_qty):
			changed = cap_free_items(rule, doc) or changed
	condition = f"`tabPricing Rule`.price_or_product_discount = '{PRICE}'"
	for name in transaction_rules(doc, condition):
		rule = pricing_rule(name)
		if (
			not (has_eligibility(rule) or has_allotment(rule))
			or not with_its_code(rule, doc)
			or not gave(rule, doc)
		):
			continue
		if not is_eligible(rule, doc, customer):
			refuse_code(rule, doc)
			doc.additional_discount_percentage = 0
			doc.discount_amount = 0
			forget(rule, doc)
			changed = True
		else:
			changed = cap_transaction_discount(rule, doc) or changed
	if changed:
		doc.calculate_taxes_and_totals()
		if doc.get("payment_schedule"):
			doc.validate_all_documents_schedule()


# -- eligibility -------------------------------------------------------------------------------------------


def is_eligible(rule: LimitedPricingRule, doc: SellingDocument, customer: str | None) -> bool:
	"""Whether ``customer`` (``doc``'s) may have ``rule``."""
	if not has_eligibility(rule):
		return True
	if not customer:
		return False
	lineage = customer_lineage(customer)
	customers = {row.customer for row in rule.eligible_customers}
	groups = {row.customer_group for row in rule.eligible_customer_groups}
	if (customers or groups) and customer not in customers and not lineage & groups:
		return False
	if lineage & {row.customer_group for row in rule.excluded_customer_groups}:
		return False
	if rule.new_customers_only or rule.minimum_customer_orders:
		orders = orders_before(customer, doc)
		if rule.new_customers_only and orders:
			return False
		if orders < cint(rule.minimum_customer_orders):
			return False
	if limit := automatic_limit(rule):
		return uses_before(customer, rule, doc) < limit
	return True


def customer_lineage(customer: str) -> set[str]:
	"""The customer's group and every group above it."""
	group: str | None = cast("str | None", frappe.get_cached_value("Customer", customer, "customer_group"))
	if not group:
		return set()
	ancestors: list[str] = get_ancestors_of("Customer Group", group)
	return {group, *ancestors}


def orders_before(customer: str, doc: SellingDocument) -> int:
	"""How many orders ``customer`` placed before ``doc``: not ``doc`` itself, nor the order an invoice was made
	from. On submit the Customer is locked first, so two first orders can't both be a new customer's."""
	if getattr(doc, "_action", None) == "submit":
		frappe.db.get_value("Customer", customer, "name", for_update=True)
	return customer_uses(customer, None, exclude=doc) - len(source_orders(doc))


def uses_before(customer: str, rule: LimitedPricingRule, doc: SellingDocument) -> int:
	"""How many times ``customer`` had the automatic ``rule`` before ``doc``: an invoice made from an order that had
	it is that order's use, so none before. On submit the rule is locked first, so two documents can't both take a
	customer's last use."""
	name = str(rule.name)
	if source_orders(doc, counted=lambda orders: orders_with_rule(orders, name)):
		return 0
	if getattr(doc, "_action", None) == "submit":
		if scheme := rule.promotional_scheme:
			frappe.db.get_value("Promotional Scheme", scheme, "name", for_update=True)
		else:
			frappe.db.get_value("Pricing Rule", name, "name", for_update=True)
	return rule_uses(customer, name, exclude=doc)


def refuse_code(rule: LimitedPricingRule, doc: SellingDocument) -> None:
	"""A coupon code's rule the customer isn't eligible for refuses the code."""
	if rule.coupon_code_based:
		frappe.throw(
			_("Coupon code {0} isn't for this customer.").format(frappe.bold(doc.coupon_code or "")),
			CouponNotEligibleError,
			title=_("Coupon Not Eligible"),
		)


def gave_free(row: "SellingLine", rule: LimitedPricingRule) -> bool:
	"""Whether ``row`` is a free item ``rule`` gave."""
	return bool(row.is_free_item) and rule.name in applied_rule_names(row.pricing_rules)


def remove(rule: LimitedPricingRule, rows: list["SellingLine"], doc: SellingDocument) -> None:
	"""Takes ``rule`` off ``doc``: the free items it gave, and its discount off its lines (the others reapplied)."""
	for row in list(doc.items):
		if gave_free(row, rule):
			doc.remove(row)
	for row in rows:
		if row.is_free_item:
			continue
		remaining = [name for name in applied_rule_names(row.pricing_rules) if name != rule.name]
		details: frappe._dict[str, object] = frappe._dict(discount_percentage=0.0, discount_amount=0.0)
		pricing: frappe._dict[str, object] = frappe._dict(
			price_list_rate=row.price_list_rate,
			currency=doc.currency,
			uom=row.uom,
			conversion_factor=row.conversion_factor,
		)
		for name in remaining:
			other = pricing_rule(name)
			if other.price_or_product_discount == PRICE:
				apply_price_discount_rule(other, details, pricing)
		row.discount_percentage = flt(details["discount_percentage"])
		row.discount_amount = flt(details["discount_amount"])
		row.rate = flt(row.price_list_rate) - row.discount_amount
		row.pricing_rules = frappe.as_json(remaining) if remaining else ""


def forget(rule: LimitedPricingRule, doc: SellingDocument) -> None:
	"""Drops ``rule`` from ``doc``'s ``pricing_rules`` (ERPNext's record of the rules it applied), so a document it
	was taken off is no use of it (``coupon_limits.rule_uses``)."""
	doc.set("pricing_rules", [detail for detail in doc.pricing_rules if detail.pricing_rule != rule.name])


def gave(rule: LimitedPricingRule, doc: SellingDocument) -> bool:
	"""Whether ``doc``'s transaction discount is the one ``rule`` sets."""
	if rule.rate_or_discount == "Discount Percentage":
		return bool(flt(rule.discount_percentage)) and flt(doc.additional_discount_percentage) == flt(
			rule.discount_percentage
		)
	if rule.rate_or_discount == "Discount Amount":
		return (
			bool(flt(rule.discount_amount))
			and not flt(doc.additional_discount_percentage)
			and flt(doc.discount_amount) == flt(rule.discount_amount)
		)
	return False


# -- how much ----------------------------------------------------------------------------------------------


def allot(rule: LimitedPricingRule, rows: list["SellingLine"]) -> bool:
	"""Writes what ``rule`` gives each of its lines under its limits; whether any line changed."""
	lines = [row for row in rows if not row.is_free_item and flt(row.qty) > 0]
	if not lines:
		return False
	prices = [unit_price(row) for row in lines]
	if flt(rule.fixed_price_set_qty):
		given = fixed_sets(rule, lines, prices)
	else:
		counted = discounted_units(rule, lines, prices)
		if amount := flt(rule.spread_discount_amount):
			given = spread(amount, [p * n for p, n in zip(prices, counted, strict=True)])
		else:
			given = [flt(row.discount_amount) * n for row, n in zip(lines, counted, strict=True)]
	given = capped(given, flt(rule.maximum_discount_amount))
	changed = False
	for row, off in zip(lines, given, strict=True):
		precision = row.precision("discount_amount")
		per_unit = round_down(off / flt(row.qty), precision)
		if per_unit != flt(row.discount_amount, precision):
			row.discount_percentage = 0
			row.discount_amount = per_unit
			row.rate = unit_price(row) - per_unit
			changed = True
	return changed


def unit_price(row: "SellingLine") -> float:
	return flt(row.rate_with_margin) or flt(row.price_list_rate)


def round_down(value: float, precision: int | None) -> float:
	scale = 10 ** cint(precision)
	return math.floor(max(0.0, value) * scale + ROUNDING_TOLERANCE) / scale


def ordered_units(lines: list["SellingLine"], prices: list[float], order: str) -> list[tuple[int, float]]:
	"""Each line's units, one entry (line index, price) per unit, the cheapest or dearest first (stable)."""
	units = [
		(index, price)
		for index, (row, price) in enumerate(zip(lines, prices, strict=True))
		for _ in range(int(flt(row.qty)))
	]
	return sorted(units, key=lambda unit: unit[1], reverse=order == DEAREST_FIRST)


def discounted_units(
	rule: LimitedPricingRule, lines: list["SellingLine"], prices: list[float]
) -> list[float]:
	"""How many units of each line get the discount: every one, or the rule's maximum quantity."""
	most = flt(rule.maximum_discounted_qty)
	if not most:
		return [flt(row.qty) for row in lines]
	if rule.discounted_qty_order == EACH_LINE:
		return [min(flt(row.qty), most) for row in lines]
	counted = [0.0] * len(lines)
	for index, _price in ordered_units(lines, prices, rule.discounted_qty_order)[: int(most)]:
		counted[index] += 1
	return counted


def spread(amount: float, bases: list[float]) -> list[float]:
	"""``amount`` once, across ``bases`` (each line's discounted units' amount) in proportion, at most their sum."""
	total = sum(bases)
	if total <= 0:
		return [0.0] * len(bases)
	off = min(amount, total)
	return [off * base / total for base in bases]


def fixed_sets(rule: LimitedPricingRule, lines: list["SellingLine"], prices: list[float]) -> list[float]:
	"""What fixed-price sets take off each line: the set units' price less the sets' price, spread over them."""
	size = int(flt(rule.fixed_price_set_qty))
	units = ordered_units(lines, prices, rule.fixed_price_set_order)
	sets = len(units) // size if size else 0
	if not rule.fixed_price_set_repeat:
		sets = min(sets, 1)
	taken = [0.0] * len(lines)
	for index, price in units[: sets * size]:
		taken[index] += price
	off = max(0.0, sum(taken) - sets * flt(rule.fixed_price_set_price))
	return spread(off, taken)


def cap_transaction_discount(rule: LimitedPricingRule, doc: SellingDocument) -> bool:
	"""Limits the transaction discount ``rule`` gave ``doc``: to its percentage of at most ``maximum_discounted_qty``
	units (issue #6, Magento's discount quantity on a cart-wide rule: the cheapest or dearest first, or so many of
	each line, at their rate), then to ``maximum_discount_amount``. Whether it changed."""
	allowed = flt(doc.discount_amount)
	if flt(rule.maximum_discounted_qty):
		lines = [row for row in doc.items if not row.is_free_item and flt(row.qty) > 0]
		prices = [flt(row.rate) for row in lines]
		counted = discounted_units(rule, lines, prices)
		base = sum(price * units for price, units in zip(prices, counted, strict=True))
		allowed = min(allowed, flt(rule.discount_percentage) * base / 100)
	if cap := flt(rule.maximum_discount_amount):
		allowed = min(allowed, cap)
	precision = doc.precision("discount_amount")
	allowed = round_down(allowed, precision)
	if allowed >= flt(doc.discount_amount, precision):
		return False
	doc.additional_discount_percentage = 0
	doc.discount_amount = allowed
	return True


def cap_free_items(rule: LimitedPricingRule, doc: SellingDocument) -> bool:
	"""A product (buy X, get Y) ``rule`` gives at most ``maximum_discounted_qty`` free units (issue #6): its free
	lines are cut, in order, to that many together. Whether any changed."""
	left = flt(rule.maximum_discounted_qty)
	changed = False
	for row in list(doc.items):
		if not gave_free(row, rule):
			continue
		keep = min(flt(row.qty), left)
		left -= keep
		if keep <= 0:
			doc.remove(row)
			changed = True
		elif keep < flt(row.qty):
			row.qty = keep
			row.stock_qty = keep * (flt(row.conversion_factor) or 1)
			changed = True
	return changed


def capped(given: list[float], cap: float) -> list[float]:
	"""``given`` scaled down to at most ``cap`` together (0: no cap)."""
	total = sum(given)
	if not cap or total <= cap:
		return given
	return [off * cap / total for off in given]


# -- the rule itself -------------------------------------------------------------------------------------------


def copy_scheme_limits(doc: LimitedPricingRule) -> None:
	"""Pricing Rule ``validate``: a rule a Promotional Scheme made takes the scheme's eligibility and per-customer
	limit (issue #5). ERPNext copies only its own fields onto a scheme's rules, saving each on every save of the
	scheme, so this runs then too."""
	if not doc.promotional_scheme:
		return
	scheme: LimitedPromotionalScheme = cast(
		"LimitedPromotionalScheme", frappe.get_doc("Promotional Scheme", doc.promotional_scheme)
	)
	for field in SCHEME_FIELDS:
		doc.set(field, scheme.get(field))
	for table, link in SCHEME_TABLES.items():
		rows = cast("list[Document]", scheme.get(table) or [])
		doc.set(table, [{link: row.get(link)} for row in rows])


def validate_pricing_rule(doc: LimitedPricingRule) -> None:
	"""Pricing Rule ``validate``: the eligibility and limits fit the rule."""
	if doc.discounted_qty_order and not flt(doc.maximum_discounted_qty):
		doc.discounted_qty_order = ""
	if not flt(doc.fixed_price_set_qty):
		doc.fixed_price_set_order, doc.fixed_price_set_price, doc.fixed_price_set_repeat = "", 0, 0
	if doc.new_customers_only and doc.minimum_customer_orders:
		throw(_("A rule for new customers only can't ask for earlier orders."))
	if has_eligibility(doc) and doc.rate_or_discount == "Rate" and not doc.coupon_code_based:
		throw(_("An automatic rule that sets the rate can't be taken back off a line: no eligibility on it."))
	if not has_allotment(doc):
		return
	if doc.price_or_product_discount != PRICE:
		# A product rule's discounted quantity caps its free units (issue #6); nothing else limits it.
		if flt(doc.maximum_discount_amount) or doc.spread_discount_amount or doc.fixed_price_set_qty:
			throw(
				_("A free-item rule is limited only by its discounted quantity: at most so many free units.")
			)
		doc.discounted_qty_order = ""
		return
	if doc.rate_or_discount == "Rate":
		throw(_("Discount limits limit a discount percentage or amount."))
	if doc.apply_on == "Transaction":
		if flt(doc.spread_discount_amount) or flt(doc.fixed_price_set_qty):
			throw(_("A spread amount or fixed-price sets need a rule on items."))
		if flt(doc.maximum_discounted_qty) and doc.rate_or_discount != "Discount Percentage":
			throw(_("A transaction rule's discounted quantity limits a discount percentage."))
	if flt(doc.spread_discount_amount) or flt(doc.fixed_price_set_qty):
		# They replace the rule's discount, which ERPNext would take off each unit first.
		doc.discount_percentage = doc.discount_amount = 0
	if flt(doc.maximum_discounted_qty) and doc.discounted_qty_order not in (*UNIT_ORDERS, EACH_LINE):
		throw(_("Say which units a limited quantity discounts."))
	if flt(doc.fixed_price_set_qty):
		if doc.fixed_price_set_order not in UNIT_ORDERS:
			throw(_("Say which units make up a fixed-price set."))
		if flt(doc.spread_discount_amount) or flt(doc.maximum_discounted_qty):
			throw(_("Fixed-price sets replace the rule's discount: no spread amount or discounted quantity."))
		if flt(doc.fixed_price_set_qty) != int(flt(doc.fixed_price_set_qty)):
			throw(_("A fixed-price set is a whole number of units."))


def throw(message: str) -> NoReturn:
	frappe.throw(message, title=_("Invalid Discount Limits"))
