# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (discount conditions, issue #1): Pricing Rule's shared use limit, schedule, shipping requirements,
combination settings and excluded items on existing sites. Idempotent."""

from webshop.webshop.discounts.fields import add_discount_limit_fields


def execute() -> None:
	add_discount_limit_fields()
