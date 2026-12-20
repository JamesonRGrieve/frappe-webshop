# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (discount limits, issue #2): Pricing Rule's per-customer limit shown on automatic rules too, and both limits'
descriptions naming POS Invoices, on existing sites. Idempotent."""

from webshop.webshop.discounts.fields import add_discount_limit_fields


def execute() -> None:
	add_discount_limit_fields()
