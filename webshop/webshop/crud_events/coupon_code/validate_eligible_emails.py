# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (coupon limits): Coupon Code ``validate`` — its eligible emails are addresses or ``*`` patterns."""

from typing import TYPE_CHECKING, cast

from webshop.webshop.discounts.coupon_limits import validate_coupon_code

if TYPE_CHECKING:
	from frappe.model.document import Document
	from webshop.webshop.discounts.fields import LimitedCouponCode


def execute(doc: "Document", _method: str | None = None) -> None:
	coupon: LimitedCouponCode = cast("LimitedCouponCode", doc)
	validate_coupon_code(coupon)
