# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (discount limits, issue #5): Promotional Scheme's eligibility and per-customer limit fields on existing
sites. Idempotent."""

from webshop.webshop.discounts.fields import add_discount_limit_fields


def execute() -> None:
	add_discount_limit_fields()
