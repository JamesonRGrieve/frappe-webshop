# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (rule limits, issue #6): Pricing Rule's discounted quantity shown on transaction and free-item rules too, on
existing sites (the fields' display conditions). Idempotent."""

from webshop.webshop.discounts.fields import add_discount_limit_fields


def execute() -> None:
	add_discount_limit_fields()
