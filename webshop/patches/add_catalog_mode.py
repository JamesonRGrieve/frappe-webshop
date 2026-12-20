# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (catalog mode, issue #8): Website Item's Catalog Only check on existing sites. Idempotent."""

from webshop.webshop.catalog_mode.fields import add_catalog_mode_fields


def execute() -> None:
	add_catalog_mode_fields()
