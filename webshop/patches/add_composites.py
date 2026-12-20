# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (composite products, issue #10): Website Item's composite choices and the selling lines' composite group on
existing sites. Idempotent."""

from webshop.webshop.composites.fields import add_composite_fields


def execute() -> None:
	add_composite_fields()
