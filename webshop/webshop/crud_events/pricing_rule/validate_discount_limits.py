# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (discount limits): Pricing Rule ``validate`` — a shipping discount's value fits its kind, and its
eligibility, per-customer limit and discount limits fit the rule (card 407)."""

from webshop.webshop.discounts import rule_limits, shipping


def execute(doc, method=None):
	shipping.validate_pricing_rule(doc)
	rule_limits.validate_pricing_rule(doc)
