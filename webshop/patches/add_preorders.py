# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (pre-orders, issue #7): Website Item's pre-order settings and the selling lines' flag on existing sites.
Idempotent."""

from webshop.webshop.preorders.fields import add_preorder_fields


def execute() -> None:
	add_preorder_fields()
