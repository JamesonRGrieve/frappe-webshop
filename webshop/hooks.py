from . import __version__ as _version

app_name = "webshop"
app_title = "Webshop"
app_publisher = "Frappe Technologies Pvt. Ltd."
app_description = "Open Source eCommerce Platform"
app_email = "contact@frappe.io"
app_license = "GNU General Public License (v3)"
app_version = _version

required_apps = ["payments", "erpnext"]

web_include_css = "webshop-web.bundle.css"

web_include_js = "web.bundle.js"

after_install = "webshop.setup.install.after_install"
on_logout = "webshop.webshop.shopping_cart.utils.clear_cart_count"
on_session_creation = [
	"webshop.webshop.utils.portal.update_debtors_account",
	"webshop.webshop.shopping_cart.utils.set_cart_count",
]
# fork (multi-store): templates link a store page at its path on the request's host (store.public_route)
jinja = {
	"methods": [
		"webshop.webshop.store.public_route",
		# fork (shipment tracking): an order's shipments, for order and delivery emails
		"webshop.webshop.shipment_tracking.tracking.webshop_shipments",
		# fork (returns): an order's return requests, for the order page
		"webshop.webshop.returns.returns.webshop_returns",
		# fork (product options): a product's options, for the product page
		"webshop.webshop.product_options.options.webshop_product_options",
		"webshop.webshop.product_options.options.webshop_line_choices",
		# fork (composites): a composite's slots (product page) and its lines as one row (cart, order, print)
		"webshop.webshop.composites.composite.webshop_composite_slots",
		"webshop.webshop.composites.composite.webshop_composite_group",
		# fork (subscriptions): a product's selling plans (product page, cart line)
		"webshop.webshop.subscriptions.plans.webshop_selling_plans",
		"webshop.webshop.subscriptions.plans.webshop_plan_item",
		# fork (line pickers): other apps' choices on a cart line (product page, cart and order rows)
		"webshop.webshop.line_pickers.pickers.webshop_line_pickers",
		"webshop.webshop.line_pickers.pickers.webshop_line_picks",
		"webshop.webshop.line_pickers.pickers.webshop_line_fields",
	]
}

# fork (languages): the shop's customer emails, edited in the desk
fixtures = [
	{
		"dt": "Email Template",
		"filters": [["name", "in", ["Webshop Abandoned Cart", "Webshop Order Confirmation"]]],
	}
]

update_website_context = [
	"webshop.webshop.shopping_cart.utils.update_website_context",
]

website_generators = ["Website Item", "Item Group"]

override_doctype_class = {
	"Payment Request": "webshop.webshop.doctype.override_doctype.payment_request.PaymentRequest",
	"Item Group": "webshop.webshop.doctype.override_doctype.item_group.WebshopItemGroup",
	"Item": "webshop.webshop.doctype.override_doctype.item.WebshopItem",
	# fork (discount limits): the charge row less the Pricing Rules' shipping discount
	"Shipping Rule": "webshop.webshop.doctype.override_doctype.shipping_rule.WebshopShippingRule",
}

doctype_js = {
	"Item": "public/js/override/item.js",
	"Homepage": "public/js/override/homepage.js",
}

doc_events = {
	"Item": {
		"on_update": [
			"webshop.webshop.crud_events.item.update_website_item.execute",
			"webshop.webshop.crud_events.item.invalidate_item_variants_cache.execute",
		],
		"before_rename": [
			"webshop.webshop.crud_events.item.validate_duplicate_website_item.execute",
		],
		"after_rename": [
			"webshop.webshop.crud_events.item.invalidate_item_variants_cache.execute",
		],
	},
	"Sales Taxes and Charges Template": {
		"on_update": [
			"webshop.webshop.doctype.webshop_settings.webshop_settings.validate_cart_settings",
		],
	},
	"Quotation": {
		"validate": [
			"webshop.webshop.crud_events.quotation.validate_shopping_cart_items.execute",
			# fork (product options): required options in the cart; options kept in the price
			"webshop.webshop.product_options.options.validate",
			# fork (discount limits): coupon eligibility and per-customer limits
			"webshop.webshop.crud_events.sales_document.enforce_coupon_limits.execute",
			# fork (rule limits): rule eligibility and discount limits
			"webshop.webshop.crud_events.sales_document.enforce_rule_limits.execute",
			# fork (catalog mode): the cart refuses catalog-only items
			"webshop.webshop.catalog_mode.catalog.refuse_catalog_items",
			# fork (pre-orders): cart lines of items selling as pre-orders are flagged
			"webshop.webshop.preorders.preorder.flag_preorder_lines",
			# fork (composites): a composite's own Item isn't sold; its parts are
			"webshop.webshop.composites.composite.refuse_bare_composites",
			# fork (subscriptions): a plan line keeps its plan's rate
			"webshop.webshop.subscriptions.plans.validate",
			# fork (cart item checks): other apps' webshop_cart_item_checks refuse an item in the cart
			"webshop.webshop.cart_checks.checks.refuse_items",
		],
		"before_validate": [
			# fork (languages): a cart keeps the language it was shopped in
			"webshop.webshop.emails.mail.remember_language",
			# fork (composites): a line of a composite removed takes the rest with it
			"webshop.webshop.composites.composite.keep_groups_whole",
			# fork (product options): the line's options priced before ERPNext prices it
			"webshop.webshop.product_options.options.before_validate",
			# fork (subscriptions): a plan line priced at its plan's rate
			"webshop.webshop.subscriptions.plans.before_validate",
		],
	},
	# fork (discount limits): coupon eligibility and per-customer limits; fork (rule limits): rule eligibility
	# and discount limits
	"Sales Order": {
		"validate": [
			"webshop.webshop.product_options.options.validate",  # fork (product options)
			"webshop.webshop.crud_events.sales_document.enforce_coupon_limits.execute",
			"webshop.webshop.crud_events.sales_document.enforce_rule_limits.execute",
			"webshop.webshop.subscriptions.plans.validate",  # fork (subscriptions)
		],
		"before_validate": [
			"webshop.webshop.composites.composite.keep_groups_whole",  # fork (composites)
			"webshop.webshop.product_options.options.before_validate",  # fork (product options)
			"webshop.webshop.subscriptions.plans.before_validate",  # fork (subscriptions)
		],
		# fork (subscriptions): plan lines start their Subscriptions; cancelling cancels them
		"on_submit": [
			"webshop.webshop.subscriptions.plans.start_subscriptions",
			# fork (languages): a shop order confirmed to its customer, in the order's language
			"webshop.webshop.emails.mail.send_order_confirmation",
		],
		"on_cancel": ["webshop.webshop.subscriptions.plans.cancel_subscriptions"],
	},
	"Sales Invoice": {
		"validate": [
			"webshop.webshop.product_options.options.validate",  # fork (product options)
			"webshop.webshop.crud_events.sales_document.enforce_coupon_limits.execute",
			"webshop.webshop.crud_events.sales_document.enforce_rule_limits.execute",
			"webshop.webshop.subscriptions.plans.validate",  # fork (subscriptions)
		],
		"before_validate": [
			"webshop.webshop.composites.composite.keep_groups_whole",  # fork (composites)
			"webshop.webshop.product_options.options.before_validate",  # fork (product options)
			"webshop.webshop.subscriptions.plans.before_validate",  # fork (subscriptions)
		],
		# fork (subscriptions): a webshop subscription's renewal invoice gets its Delivery Note
		"on_submit": ["webshop.webshop.subscriptions.plans.deliver_renewal"],
	},
	# fork (discount limits): coupon eligibility and per-customer limits on POS sales too (issue #3)
	"POS Invoice": {
		"validate": [
			"webshop.webshop.crud_events.sales_document.enforce_coupon_limits.execute",
		],
	},
	"Pricing Rule": {
		"validate": ["webshop.webshop.crud_events.pricing_rule.validate_discount_limits.execute"],
	},
	# fork (abandoned carts): an unsubscribe takes the address off the store's marketing list
	"Email Unsubscribe": {
		"after_insert": ["webshop.webshop.abandoned_carts.consent.record_unsubscribe"],
	},
	"Price List": {
		"validate": ["webshop.webshop.crud_events.price_list.check_impact_on_cart.execute"],
	},
	"Tax Rule": {
		"validate": [
			"webshop.webshop.crud_events.tax_rule.validate_use_for_cart.execute",
		],
	},
	# fork (multi-store): coupon codes are unique per store, not site-wide
	"Coupon Code": {
		"validate": [
			"webshop.webshop.crud_events.coupon_code.validate_store_unique.execute",
			# fork (discount limits): eligible emails are addresses or patterns
			"webshop.webshop.crud_events.coupon_code.validate_eligible_emails.execute",
		],
	},
}

# fork (abandoned carts): reminders of carts left without ordering, to opted-in customers only
scheduler_events = {
	"hourly": ["webshop.webshop.abandoned_carts.reminders.send_reminders"],
}

has_website_permission = {
	"Website Item": "webshop.webshop.doctype.website_item.website_item.has_website_permission_for_website_item",
	"Item Group": "webshop.webshop.doctype.website_item.website_item.has_website_permission_for_item_group",
}
