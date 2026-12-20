# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (product options, issue #9): Website Item's Product Options and the selling lines' option fields on existing
sites. Idempotent."""

from webshop.webshop.product_options.fields import add_product_option_fields


def execute() -> None:
	add_product_option_fields()
