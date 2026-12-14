# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (subscriptions, issue #11): a way to buy a product by subscription, on an ERPNext Subscription Plan
(``subscriptions``)."""

from frappe.model.document import Document


class WebshopSellingPlan(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		billing_interval: DF.Data | None
		billing_interval_count: DF.Int
		currency: DF.Link | None
		description: DF.SmallText | None
		enabled: DF.Check
		item: DF.Link | None
		label: DF.Data
		plan_name: DF.Data
		subscription_plan: DF.Link
	# end: auto-generated types
