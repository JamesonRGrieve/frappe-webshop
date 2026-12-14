# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (rule limits): Quotation, Sales Order and Sales Invoice ``validate`` — the Pricing Rules ERPNext applied go
only where their conditions hold (issue #1, ``webshop.webshop.discounts.rule_conditions``), only to customers they
are for, and give no more than their limits (``webshop.webshop.discounts.rule_limits``)."""

from webshop.webshop.discounts import rule_conditions, rule_limits


def execute(doc, method=None):
	rule_conditions.enforce(doc)
	rule_limits.enforce(doc)
