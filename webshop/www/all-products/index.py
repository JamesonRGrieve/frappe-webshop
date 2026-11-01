import frappe
from frappe.utils import cint

from webshop.webshop.product_data_engine.filters import ProductFiltersBuilder
from webshop.webshop.store import get_request_store_any

sitemap = 1


def get_context(context):
	# Add homepage as parent
	context.body_class = "product-page"
	context.parents = [{"name": frappe._("Home"), "route": "/"}]

	filter_engine = ProductFiltersBuilder()
	context.field_filters = filter_engine.get_field_filters()
	context.attribute_filters = filter_engine.get_attribute_filters()

	context.page_length = cint(frappe.db.get_single_value("Webshop Settings", "products_per_page")) or 20

	# The request's store may put its own HTML above the listing (e.g. "coming soon" and an enquiry form), also before
	# it is enabled.
	store = get_request_store_any()
	context.listing_intro = frappe.db.get_value("Webshop Store", store, "listing_intro") if store else None

	context.no_cache = 1
