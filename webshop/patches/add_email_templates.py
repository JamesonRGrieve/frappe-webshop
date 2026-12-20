# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (languages, issue #12): Webshop Settings' Email Template choices on existing sites. Idempotent."""

from webshop.webshop.emails.fields import add_email_template_fields


def execute() -> None:
	add_email_template_fields()
