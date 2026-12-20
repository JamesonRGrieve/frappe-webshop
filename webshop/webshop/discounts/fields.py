# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (discount limits): the fields the fork adds to ERPNext's Coupon Code and Pricing Rule, created on
install and by the ``add_discount_limits`` patch (idempotent: ``create_custom_fields`` updates them).

Their types: ``LimitedCouponCode``, ``LimitedPricingRule`` and ``LimitedPromotionalScheme`` are ERPNext's classes
with these fields, and ``SellingDocument`` / ``SellingLine`` what the limits read and write on a Quotation, Sales
Order, Sales Invoice or POS Invoice and its lines. Nothing here exists at run time; a document is cast to its type
(``cast("LimitedPricingRule", doc)``)."""

from typing import TYPE_CHECKING, Final

from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

if TYPE_CHECKING:
	from collections.abc import Mapping
	from typing import Protocol

	from erpnext.accounts.doctype.coupon_code.coupon_code import CouponCode
	from erpnext.accounts.doctype.pricing_rule.pricing_rule import PricingRule
	from erpnext.accounts.doctype.promotional_scheme.promotional_scheme import PromotionalScheme
	from frappe.types import DF
	from webshop.webshop.doctype.webshop_coupon_customer.webshop_coupon_customer import WebshopCouponCustomer
	from webshop.webshop.doctype.webshop_discount_customer_group.webshop_discount_customer_group import (
		WebshopDiscountCustomerGroup,
	)
	from webshop.webshop.doctype.webshop_discount_item.webshop_discount_item import WebshopDiscountItem
	from webshop.webshop.doctype.webshop_discount_schedule.webshop_discount_schedule import (
		WebshopDiscountSchedule,
	)
	from webshop.webshop.doctype.webshop_shipping_discount_item.webshop_shipping_discount_item import (
		WebshopShippingDiscountItem,
	)
	from webshop.webshop.doctype.webshop_shipping_discount_rule.webshop_shipping_discount_rule import (
		WebshopShippingDiscountRule,
	)
	from webshop.webshop.doctype.webshop_shipping_discount_zone.webshop_shipping_discount_zone import (
		WebshopShippingDiscountZone,
	)

	class LimitedCouponCode(CouponCode):
		webshop_store: DF.Link | None  # store-scoped codes (store.COUPON_STORE_FIELD)
		maximum_use_per_customer: DF.Int
		eligible_customers: DF.TableMultiSelect[WebshopCouponCustomer]
		eligible_emails: DF.SmallText | None

	class LimitedPricingRule(PricingRule):
		maximum_use_per_customer: DF.Int
		shipping_discount: DF.Literal["", "Free Shipping", "Percentage", "Amount"]
		shipping_discount_value: DF.Float
		shipping_discount_cap: DF.Currency
		max_shipping_charge: DF.Currency
		shipping_discount_rules: DF.TableMultiSelect[WebshopShippingDiscountRule]
		shipping_discount_zones: DF.Table[WebshopShippingDiscountZone]
		shipping_discount_items: DF.Table[WebshopShippingDiscountItem]
		eligible_customers: DF.TableMultiSelect[WebshopCouponCustomer]
		eligible_customer_groups: DF.TableMultiSelect[WebshopDiscountCustomerGroup]
		excluded_customer_groups: DF.TableMultiSelect[WebshopDiscountCustomerGroup]
		new_customers_only: DF.Check
		minimum_customer_orders: DF.Int
		maximum_discount_amount: DF.Currency
		spread_discount_amount: DF.Currency
		maximum_discounted_qty: DF.Float
		discounted_qty_order: DF.Literal["", "Cheapest First", "Dearest First", "Each Line"]
		fixed_price_set_qty: DF.Float
		fixed_price_set_price: DF.Currency
		fixed_price_set_order: DF.Literal["", "Cheapest First", "Dearest First"]
		fixed_price_set_repeat: DF.Check
		shared_use_limit: DF.Int
		exclusive_discount: DF.Check
		stop_further_rules: DF.Check
		excluded_items: DF.Table[WebshopDiscountItem]
		discount_schedule: DF.Table[WebshopDiscountSchedule]
		required_shipping_rules: DF.TableMultiSelect[WebshopShippingDiscountRule]
		required_shipping_zones: DF.Table[WebshopShippingDiscountZone]

	class LimitedPromotionalScheme(PromotionalScheme):
		eligible_customers: DF.TableMultiSelect[WebshopCouponCustomer]
		eligible_customer_groups: DF.TableMultiSelect[WebshopDiscountCustomerGroup]
		excluded_customer_groups: DF.TableMultiSelect[WebshopDiscountCustomerGroup]
		new_customers_only: DF.Check
		minimum_customer_orders: DF.Int
		maximum_use_per_customer: DF.Int

	class SellingLine(Protocol):
		"""A line of a Quotation, Sales Order, Sales Invoice or POS Invoice. ``get`` reads a field only some of
		them have (an invoice line's ``sales_order``)."""

		name: str | None
		item_code: str
		qty: float
		stock_qty: float
		uom: str
		conversion_factor: float
		rate: float
		price_list_rate: float
		rate_with_margin: float
		discount_percentage: float
		discount_amount: float
		amount: float
		base_net_amount: float
		total_weight: float
		pricing_rules: str | None
		is_free_item: bool | int

		def get(self, key: str, /) -> object: ...

		def precision(self, fieldname: str, /) -> int | None: ...

	class AppliedRule(Protocol):
		"""A row of a selling document's ``pricing_rules`` (ERPNext's Pricing Rule Detail)."""

		pricing_rule: str

	class SellingDocument(Protocol):
		"""A Quotation, Sales Order, Sales Invoice or POS Invoice. ``get`` reads a field only some of them have
		(``is_return``, ``customer``, ``payment_schedule``, ...)."""

		doctype: str
		name: str | None
		currency: str
		company_currency: str
		conversion_rate: float
		coupon_code: str | None
		shipping_rule: str | None
		total: float
		total_qty: float
		discount_amount: float
		additional_discount_percentage: float

		@property
		def items(self) -> list[SellingLine]: ...

		@property
		def pricing_rules(self) -> list[AppliedRule]: ...

		def get(self, key: str, /) -> object: ...

		def set(self, key: str, value: object, /) -> None: ...

		def remove(self, row: SellingLine, /) -> None: ...

		def is_new(self) -> bool: ...

		def precision(self, fieldname: str, /) -> int | None: ...

		def get_shipping_address(self) -> Mapping[str, object] | None: ...

		def calculate_taxes_and_totals(self) -> None: ...

		def validate_all_documents_schedule(self) -> None: ...


FREE_SHIPPING, PERCENTAGE, AMOUNT = "Free Shipping", "Percentage", "Amount"
SHIPPING_DISCOUNTS = (FREE_SHIPPING, PERCENTAGE, AMOUNT)
# Which units a rule's limited quantity, or its fixed-price sets, take (card 407).
CHEAPEST_FIRST: Final = "Cheapest First"
DEAREST_FIRST: Final = "Dearest First"
EACH_LINE: Final = "Each Line"
UNIT_ORDERS = (CHEAPEST_FIRST, DEAREST_FIRST)

PER_CUSTOMER_DESCRIPTION = (
	"0: no limit. A use is a submitted Sales Order, or a submitted Sales or POS Invoice not made from an order "
	"that used it; cancelled documents and returns don't count."
)

COUPON_CODE_FIELDS = [
	{
		"fieldname": "maximum_use_per_customer",
		"fieldtype": "Int",
		"label": "Maximum Use per Customer",
		"insert_after": "used",
		"non_negative": 1,
		"description": "How many times each customer may use this code. " + PER_CUSTOMER_DESCRIPTION,
	},
	{
		"fieldname": "webshop_eligibility_section",
		"fieldtype": "Section Break",
		"label": "Eligibility",
		"insert_after": "amended_from",
		"collapsible": 1,
	},
	{
		"fieldname": "eligible_customers",
		"fieldtype": "Table MultiSelect",
		"label": "Eligible Customers",
		"options": "Webshop Coupon Customer",
		"insert_after": "webshop_eligibility_section",
		"description": "Only these customers may use the code. Empty: every customer.",
	},
	{
		"fieldname": "eligible_emails",
		"fieldtype": "Small Text",
		"label": "Eligible Emails",
		"insert_after": "eligible_customers",
		"description": "One address per line; * matches anything (*@example.com). Only an order or invoice whose "
		"contact email, or whose customer's email, matches one may use the code. Empty: any address.",
	},
]

PRICING_RULE_FIELDS = [
	{
		"fieldname": "maximum_use_per_customer",
		"fieldtype": "Int",
		"label": "Maximum Use per Customer",
		"insert_after": "coupon_code_based",
		"non_negative": 1,
		# Shown on every rule (issue #2); set empty so the update clears the coupon-only condition on old sites.
		"depends_on": "",
		"description": "How many times each customer may have this rule: with coupon codes, uses of any of its "
		"codes together; without, documents it was applied to (an automatic rule past the limit is taken off). "
		+ PER_CUSTOMER_DESCRIPTION,
	},
	{
		"fieldname": "webshop_shipping_section",
		"fieldtype": "Section Break",
		"label": "Shipping Discount",
		"insert_after": "for_price_list",
		"collapsible": 1,
	},
	{
		"fieldname": "shipping_discount",
		"fieldtype": "Select",
		"label": "Shipping Discount",
		"options": "\n" + "\n".join(SHIPPING_DISCOUNTS),
		"insert_after": "webshop_shipping_section",
		"description": "Taken off the charge of the document's Shipping Rule when this rule applies to it. When "
		"several rules give one, the largest is given.",
	},
	{
		"fieldname": "shipping_discount_value",
		"fieldtype": "Float",
		"label": "Shipping Discount Value",
		"insert_after": "shipping_discount",
		"depends_on": "eval:['Percentage', 'Amount'].includes(doc.shipping_discount)",
		"description": "The percentage, or the amount in the rule's currency, off the shipping charge.",
	},
	{
		"fieldname": "shipping_discount_cap",
		"fieldtype": "Currency",
		"label": "Shipping Discount Cap",
		"options": "currency",
		"insert_after": "shipping_discount_value",
		"depends_on": "shipping_discount",
		"description": "At most this much off the shipping charge. 0: no cap.",
	},
	{
		"fieldname": "max_shipping_charge",
		"fieldtype": "Currency",
		"label": "Maximum Shipping Charge",
		"options": "currency",
		"insert_after": "shipping_discount_cap",
		"depends_on": "shipping_discount",
		"description": "Only a shipping charge of at most this much is discounted. 0: any charge.",
	},
	{
		"fieldname": "webshop_shipping_column",
		"fieldtype": "Column Break",
		"insert_after": "max_shipping_charge",
	},
	{
		"fieldname": "shipping_discount_rules",
		"fieldtype": "Table MultiSelect",
		"label": "Shipping Rules",
		"options": "Webshop Shipping Discount Rule",
		"insert_after": "webshop_shipping_column",
		"depends_on": "shipping_discount",
		"description": "Only on these shipping methods. Empty: every one.",
	},
	{
		"fieldname": "shipping_discount_zones",
		"fieldtype": "Table",
		"label": "Shipping Zones",
		"options": "Webshop Shipping Discount Zone",
		"insert_after": "shipping_discount_rules",
		"depends_on": "shipping_discount",
		"description": "Only to these destinations (the shipping address). Empty: everywhere.",
	},
	{
		"fieldname": "shipping_discount_items",
		"fieldtype": "Table",
		"label": "Shipping Items",
		"options": "Webshop Shipping Discount Item",
		"insert_after": "shipping_discount_zones",
		"depends_on": "shipping_discount",
		"description": "Only the part of the charge these items bring: the charge less what the same Shipping "
		"Rule charges for the other items alone. Empty: the whole charge.",
	},
]

# Card 407: who a rule is for beyond ERPNext's one customer or group, and how much of it a document gets.
PRICING_RULE_ELIGIBILITY_FIELDS = [
	{
		"fieldname": "webshop_eligibility_section",
		"fieldtype": "Section Break",
		"label": "Eligibility",
		"insert_after": "supplier_group",
		"collapsible": 1,
		"depends_on": "selling",
	},
	{
		"fieldname": "eligible_customers",
		"fieldtype": "Table MultiSelect",
		"label": "Eligible Customers",
		"options": "Webshop Coupon Customer",
		"insert_after": "webshop_eligibility_section",
		"description": "Only these customers, and the customers of the Eligible Customer Groups (a segment). Both "
		"empty: every customer.",
	},
	{
		"fieldname": "eligible_customer_groups",
		"fieldtype": "Table MultiSelect",
		"label": "Eligible Customer Groups",
		"options": "Webshop Discount Customer Group",
		"insert_after": "eligible_customers",
		"description": "Only customers of these groups (or groups under them), and the Eligible Customers.",
	},
	{
		"fieldname": "excluded_customer_groups",
		"fieldtype": "Table MultiSelect",
		"label": "Excluded Customer Groups",
		"options": "Webshop Discount Customer Group",
		"insert_after": "eligible_customer_groups",
		"description": "Never customers of these groups (or groups under them).",
	},
	{
		"fieldname": "webshop_eligibility_column",
		"fieldtype": "Column Break",
		"insert_after": "excluded_customer_groups",
	},
	{
		"fieldname": "new_customers_only",
		"fieldtype": "Check",
		"label": "New Customers Only",
		"insert_after": "webshop_eligibility_column",
		"description": "Only customers with no order yet. An order: a submitted Sales Order, or a submitted Sales "
		"or POS Invoice not made from an order; cancelled documents and returns don't count.",
	},
	{
		"fieldname": "minimum_customer_orders",
		"fieldtype": "Int",
		"label": "Minimum Customer Orders",
		"insert_after": "new_customers_only",
		"non_negative": 1,
		"depends_on": "eval:!doc.new_customers_only",
		"description": "Only customers with at least this many orders already. 0: any customer.",
	},
]

PRICING_RULE_ALLOTMENT_FIELDS = [
	{
		"fieldname": "webshop_limits_section",
		"fieldtype": "Section Break",
		"label": "Discount Limits",
		"insert_after": "shipping_discount_items",
		"collapsible": 1,
		# A product rule's discounted quantity caps its free units too (issue #6); empty clears the old condition.
		"depends_on": "",
	},
	{
		"fieldname": "maximum_discount_amount",
		"fieldtype": "Currency",
		"label": "Maximum Discount Amount",
		"options": "currency",
		"insert_after": "webshop_limits_section",
		"non_negative": 1,
		"depends_on": "eval:doc.price_or_product_discount == 'Price'",
		"description": "At most this much off a document, all its lines together (a transaction rule: off the "
		"document). 0: no cap.",
	},
	{
		"fieldname": "spread_discount_amount",
		"fieldtype": "Currency",
		"label": "Spread Discount Amount",
		"options": "currency",
		"insert_after": "maximum_discount_amount",
		"non_negative": 1,
		"depends_on": "eval:doc.price_or_product_discount == 'Price' && doc.apply_on != 'Transaction'",
		"description": "This much off once per document, spread across the lines the rule applies to in "
		"proportion to their amounts (at most their amount), instead of the rule's discount off each unit. "
		"0: none.",
	},
	{
		"fieldname": "maximum_discounted_qty",
		"fieldtype": "Float",
		"label": "Maximum Discounted Quantity",
		"insert_after": "spread_discount_amount",
		"non_negative": 1,
		# Every rule (issue #6): a transaction percentage rule, and a product rule's free units, too.
		"depends_on": "",
		"description": "At most this many units get the discount (a transaction rule: its percentage of them; a "
		"free-item rule: at most this many free units). 0: every unit.",
	},
	{
		"fieldname": "discounted_qty_order",
		"fieldtype": "Select",
		"label": "Discounted Units",
		"options": "\n" + "\n".join((*UNIT_ORDERS, EACH_LINE)),
		"insert_after": "maximum_discounted_qty",
		"depends_on": "eval:doc.maximum_discounted_qty && doc.price_or_product_discount == 'Price'",
		"description": "Which units: the cheapest or dearest first (all lines together), or at most that many of "
		"each line.",
	},
	{
		"fieldname": "webshop_limits_column",
		"fieldtype": "Column Break",
		"insert_after": "discounted_qty_order",
	},
	{
		"fieldname": "fixed_price_set_qty",
		"fieldtype": "Float",
		"label": "Fixed Price Set Quantity",
		"insert_after": "webshop_limits_column",
		"non_negative": 1,
		"depends_on": "eval:doc.price_or_product_discount == 'Price' && doc.apply_on != 'Transaction'",
		"description": 'So many units of the rule\'s items together for the Fixed Price Set Price ("3 for 10"), '
		"instead of the rule's discount. 0: no set.",
	},
	{
		"fieldname": "fixed_price_set_price",
		"fieldtype": "Currency",
		"label": "Fixed Price Set Price",
		"options": "currency",
		"insert_after": "fixed_price_set_qty",
		"non_negative": 1,
		"depends_on": "fixed_price_set_qty",
		"description": "What one set costs.",
	},
	{
		"fieldname": "fixed_price_set_order",
		"fieldtype": "Select",
		"label": "Set Units",
		"options": "\n" + "\n".join(UNIT_ORDERS),
		"insert_after": "fixed_price_set_price",
		"depends_on": "fixed_price_set_qty",
		"description": "Which units make up the sets: the cheapest or the dearest first.",
	},
	{
		"fieldname": "fixed_price_set_repeat",
		"fieldtype": "Check",
		"label": "Repeat Sets",
		"insert_after": "fixed_price_set_order",
		"depends_on": "fixed_price_set_qty",
		"description": "As many sets as the units make up; else one set per document.",
	},
]


# Issue #1: when and with what a rule applies beyond ERPNext's own conditions (``rule_conditions``).
WEEKDAYS: Final = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
PRICING_RULE_CONDITION_FIELDS = [
	{
		"fieldname": "webshop_conditions_section",
		"fieldtype": "Section Break",
		"label": "Discount Conditions",
		"insert_after": "fixed_price_set_repeat",
		"collapsible": 1,
		"depends_on": "selling",
	},
	{
		"fieldname": "shared_use_limit",
		"fieldtype": "Int",
		"label": "Shared Use Limit",
		"insert_after": "webshop_conditions_section",
		"non_negative": 1,
		"description": "How many times the rule may be had altogether, by every customer: with coupon codes, uses of "
		"any of its codes; without, documents it was applied to. 0: no limit. " + PER_CUSTOMER_DESCRIPTION,
	},
	{
		"fieldname": "exclusive_discount",
		"fieldtype": "Check",
		"label": "Not Combined with Other Discounts",
		"insert_after": "shared_use_limit",
		"description": "When it applies, no other rule does on the document (of several such, the one of highest "
		"priority).",
	},
	{
		"fieldname": "stop_further_rules",
		"fieldtype": "Check",
		"label": "Discard Lower-Priority Rules",
		"insert_after": "exclusive_discount",
		"description": "When it applies, rules of lower priority don't, on the whole document.",
	},
	{
		"fieldname": "excluded_items",
		"fieldtype": "Table",
		"label": "Excluded Items",
		"options": "Webshop Discount Item",
		"insert_after": "stop_further_rules",
		"description": "Never these items (a template: its variants too) or item groups (with the groups under "
		"them). A transaction rule's discount is then of the other lines only.",
	},
	{
		"fieldname": "webshop_conditions_column",
		"fieldtype": "Column Break",
		"insert_after": "excluded_items",
	},
	{
		"fieldname": "discount_schedule",
		"fieldtype": "Table",
		"label": "Schedule",
		"options": "Webshop Discount Schedule",
		"insert_after": "webshop_conditions_column",
		"description": "Only in these windows, on the document's date (and, dated today, at the current time). "
		"Empty: always.",
	},
	{
		"fieldname": "required_shipping_rules",
		"fieldtype": "Table MultiSelect",
		"label": "Only with Shipping Rules",
		"options": "Webshop Shipping Discount Rule",
		"insert_after": "discount_schedule",
		"description": "Only on a document shipped by one of these. Empty: any or none.",
	},
	{
		"fieldname": "required_shipping_zones",
		"fieldtype": "Table",
		"label": "Only to Shipping Zones",
		"options": "Webshop Shipping Discount Zone",
		"insert_after": "required_shipping_rules",
		"description": "Only on a document shipped to one of these (its shipping address). Empty: anywhere.",
	},
]


# Issue #5: a Promotional Scheme's eligibility and per-customer limit, copied onto the Pricing Rules it makes
# (rule_limits.copy_scheme_limits); the limit counts the scheme's uses, any of its rules.
PROMOTIONAL_SCHEME_FIELDS = [
	*PRICING_RULE_ELIGIBILITY_FIELDS,
	{
		"fieldname": "maximum_use_per_customer",
		"fieldtype": "Int",
		"label": "Maximum Use per Customer",
		"insert_after": "minimum_customer_orders",
		"non_negative": 1,
		"description": "How many times each customer may have this scheme: documents any of its rules was applied to "
		"(past the limit its rules are taken off). " + PER_CUSTOMER_DESCRIPTION,
	},
]


def add_discount_limit_fields() -> None:
	"""Coupon Code's per-customer limit and eligibility, Pricing Rule's per-customer limit, shipping discount (card
	405), eligibility and discount limits (card 407), conditions (issue #1), and Promotional Scheme's eligibility and per-customer limit
	(issue #5) (install + patches; idempotent)."""
	create_custom_fields(
		{
			"Coupon Code": COUPON_CODE_FIELDS,
			"Pricing Rule": PRICING_RULE_FIELDS
			+ PRICING_RULE_ELIGIBILITY_FIELDS
			+ PRICING_RULE_ALLOTMENT_FIELDS
			+ PRICING_RULE_CONDITION_FIELDS,
			"Promotional Scheme": PROMOTIONAL_SCHEME_FIELDS,
		},
		update=True,
	)
