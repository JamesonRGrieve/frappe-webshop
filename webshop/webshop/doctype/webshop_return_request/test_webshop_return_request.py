# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork: Webshop Return Request's schema check. Its behaviour is tested with the feature (``returns.test_returns``)."""

from webshop.tests import schema


class TestWebshopReturnRequestSchema(schema.SchemaCase):
	DOCTYPE = "Webshop Return Request"
