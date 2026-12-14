# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork: Webshop Selling Plan's schema check. Its use is tested with the feature (``subscriptions.test_subscriptions``)."""

from webshop.tests import schema


class TestWebshopSellingPlanSchema(schema.SchemaCase):
	DOCTYPE = "Webshop Selling Plan"
