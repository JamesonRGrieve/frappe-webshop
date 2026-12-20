# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (abandoned carts, issue #16): Webshop Settings' marketing fields and the cart's reminder mark on existing
sites (a store's are in its own schema). Idempotent."""

from webshop.webshop.abandoned_carts.fields import add_abandoned_cart_fields


def execute() -> None:
	add_abandoned_cart_fields()
