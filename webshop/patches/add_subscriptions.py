# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (subscriptions, issue #11): Website Item's selling plans, the selling lines' plan, the Sales Order line's
Subscription and the Subscription's order on existing sites. Idempotent."""

from webshop.webshop.subscriptions.fields import add_subscription_fields


def execute() -> None:
	add_subscription_fields()
