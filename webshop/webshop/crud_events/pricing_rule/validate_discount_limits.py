# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (discount limits): Pricing Rule ``validate`` — a Promotional Scheme's rule takes the scheme's eligibility and
per-customer limit (issue #5), a shipping discount's value fits its kind, and its eligibility, per-customer limit and
discount limits fit the rule (card 407)."""

from typing import TYPE_CHECKING, cast

from webshop.webshop.discounts import rule_limits, shipping

if TYPE_CHECKING:
	from frappe.model.document import Document
	from webshop.webshop.discounts.fields import LimitedPricingRule


def execute(doc: "Document", _method: str | None = None) -> None:
	rule: LimitedPricingRule = cast("LimitedPricingRule", doc)
	rule_limits.copy_scheme_limits(rule)
	shipping.validate_pricing_rule(rule)
	rule_limits.validate_pricing_rule(rule)
