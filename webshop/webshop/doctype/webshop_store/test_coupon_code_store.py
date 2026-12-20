# SPDX-License-Identifier: AGPL-3.0-or-later
"""Store-scoped coupon codes (fork) against a real test site: codes are unique per store rather than
site-wide, a code with no store applies in (and clashes with) every store, a cart applies only its
own store's codes, and the migration patch is idempotent.

The request → store resolver belongs to another app (frappe-public-site-router), so the cart tests
substitute only that seam; everything else runs against the real database."""

from typing import TYPE_CHECKING, cast
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from webshop.patches.scope_coupon_codes_to_stores import execute as run_coupon_patch

# Imported before any test patches the resolver: Frappe imports doc_event modules lazily, and this one binds
# get_current_store by name, so a first import inside patch(STORE_RESOLVERS[0]) would keep the mock for good and
# leak a store into every later test (upstream's cart tests then fail with "not sold in this store").
from webshop.webshop.crud_events.coupon_code import validate_store_unique
from webshop.webshop.crud_events.quotation import validate_shopping_cart_items
from webshop.webshop.doctype.webshop_store.test_webshop_store import make_store
from webshop.webshop.doctype.website_item.website_item import make_website_item
from webshop.webshop.shopping_cart.cart import apply_coupon_code, update_cart
from webshop.webshop.store import COUPON_TABLE, unique_code_index

if TYPE_CHECKING:
	from erpnext.selling.doctype.quotation.quotation import Quotation
	from webshop.webshop.discounts.fields import LimitedCouponCode

test_dependencies: list[str] = ["Price List", "Customer Group", "Currency Exchange", "Item"]

STORE_A = "_Test Coupon Store A"
STORE_B = "_Test Coupon Store B"
CART_USER = "test_coupon_cart_user@example.com"
STORE_RESOLVERS = (
	"webshop.webshop.store.get_current_store",
	f"{validate_shopping_cart_items.__name__}.get_current_store",
)


def make_coupon(code: str, store: str | None = None, name: str | None = None) -> LimitedCouponCode:
	coupon = frappe.get_doc(
		{
			"doctype": "Coupon Code",
			"coupon_name": name or (f"{code} - {store}" if store else code),
			"coupon_type": "Promotional",
			"coupon_code": code,
			"from_external_ecomm_platform": 1,
			"webshop_store": store,
		}
	)
	return cast("LimitedCouponCode", coupon.insert())


def website_item_of(item_code: str) -> str:
	"""``item_code``'s Website Item, made if it has none."""
	web_item = frappe.db.get_value("Website Item", {"item_code": item_code})
	if web_item:
		return str(web_item)
	made: list[str] = make_website_item(frappe.get_cached_doc("Item", item_code))
	return made[0]


def make_cart(store: str | None) -> None:
	"""A cart of CART_USER's on ``store``'s host (None: a site without stores) holding one of its items."""
	if not frappe.db.get_value(
		"Item Price", {"price_list": "_Test Price List India", "item_code": "_Test Item"}
	):
		frappe.get_doc(
			{
				"doctype": "Item Price",
				"price_list": "_Test Price List India",
				"item_code": "_Test Item",
				"price_list_rate": 10,
			}
		).insert()
	frappe.db.set_value("Website Item", website_item_of("_Test Item"), "webshop_store", store)
	if not frappe.db.exists("User", CART_USER):
		user = frappe.new_doc("User")
		user.update(
			{
				"user_type": "Website User",
				"email": CART_USER,
				"send_welcome_email": 0,
				"first_name": "Coupon Cart",
			}
		)
		user.insert(ignore_permissions=True)
		user.add_roles("Customer")
	frappe.set_user(CART_USER)
	update_cart("_Test Item", 1)


def apply_in_store(store: str | None, code: str) -> "Quotation":
	"""``code`` applied to CART_USER's cart on ``store``'s host: its quotation."""
	with patch(STORE_RESOLVERS[0], return_value=store), patch(STORE_RESOLVERS[1], return_value=store):
		frappe.local.shopping_cart_settings = None
		make_cart(store)
		quotation: Quotation = apply_coupon_code(code, None)
		return quotation


class StoreCartTestCase(FrappeTestCase):
	"""Webshop Settings for _Test Company and two stores on it, every test rolled back."""

	def setUp(self) -> None:
		frappe.set_user("Administrator")
		settings = frappe.get_doc("Webshop Settings")
		settings.update(
			{
				"enabled": 1,
				"company": "_Test Company",
				"default_customer_group": "_Test Customer Group",
				"quotation_series": "_T-Quotation-",
				"price_list": "_Test Price List India",
			}
		)
		settings.save()
		frappe.local.shopping_cart_settings = None
		for store in (STORE_A, STORE_B):
			make_store(store, "_Test Company", "_Test Price List India")

	def tearDown(self) -> None:
		frappe.set_user("Administrator")
		frappe.db.rollback()
		frappe.clear_document_cache("Webshop Settings", "Webshop Settings")
		frappe.local.shopping_cart_settings = None


class TestCouponCodeStore(StoreCartTestCase):
	@classmethod
	def tearDownClass(cls) -> None:
		# the patch tests' DDL commits implicitly, so setUp's stores outlive the rollback
		for store in (STORE_A, STORE_B):
			if frappe.db.exists("Webshop Store", store):
				frappe.delete_doc("Webshop Store", store, force=True)
		frappe.db.commit()

	# uniqueness
	def test_same_code_in_different_stores(self) -> None:
		make_coupon("_TSAVE10", STORE_A)
		make_coupon("_TSAVE10", STORE_B)
		self.assertEqual(frappe.db.count("Coupon Code", {"coupon_code": "_TSAVE10"}), 2)

	def test_same_code_twice_in_one_store(self) -> None:
		make_coupon("_TSAVE10", STORE_A)
		with self.assertRaises(frappe.UniqueValidationError):
			make_coupon("_TSAVE10", STORE_A, name="_TSAVE10 - again")

	def test_store_less_code_clashes_with_any_store(self) -> None:
		make_coupon("_TSAVE10", STORE_A)
		with self.assertRaises(frappe.UniqueValidationError):
			make_coupon("_TSAVE10")

	def test_store_code_clashes_with_store_less_code(self) -> None:
		make_coupon("_TSAVE10")
		with self.assertRaises(frappe.UniqueValidationError):
			make_coupon("_TSAVE10", STORE_B)

	def test_store_less_codes_stay_unique(self) -> None:
		make_coupon("_TSAVE10")
		with self.assertRaises(frappe.UniqueValidationError):
			make_coupon("_TSAVE10", name="_TSAVE10 again")

	def test_resaving_a_code_is_not_a_clash(self) -> None:
		coupon = make_coupon("_TSAVE10", STORE_A)
		coupon.description = "changed"
		coupon.save()

	def test_code_less_coupon_is_not_checked(self) -> None:
		# A document without a code has nothing to clash with.
		blank = frappe.get_doc({"doctype": "Coupon Code", "coupon_code": "", "name": "_TBLANK"})
		self.assertIsNone(validate_store_unique.execute(blank))

	def test_coupon_name_stays_unique(self) -> None:
		make_coupon("_TSAVE10", STORE_A, name="_TSAVE10 shared name")
		with self.assertRaises(frappe.DuplicateEntryError):
			make_coupon("_TSAVE20", STORE_B, name="_TSAVE10 shared name")

	# the cart
	def test_cart_applies_its_own_stores_code(self) -> None:
		make_coupon("_TSAVE10", STORE_A)
		make_coupon("_TSAVE10", STORE_B)
		self.assertEqual(apply_in_store(STORE_B, "_TSAVE10").coupon_code, f"_TSAVE10 - {STORE_B}")

	def test_cart_rejects_another_stores_code(self) -> None:
		make_coupon("_TSAVE10", STORE_A)
		with self.assertRaisesRegex(frappe.ValidationError, "Please enter a valid coupon code"):
			apply_in_store(STORE_B, "_TSAVE10")

	def test_store_less_code_applies_in_every_store(self) -> None:
		make_coupon("_TSAVE10")
		self.assertEqual(apply_in_store(STORE_A, "_TSAVE10").coupon_code, "_TSAVE10")
		frappe.set_user("Administrator")
		self.assertEqual(apply_in_store(STORE_B, "_TSAVE10").coupon_code, "_TSAVE10")

	def test_cart_without_store_applies_store_less_code(self) -> None:
		# a single-store site: no store resolves, codes have no store — upstream behaviour
		make_coupon("_TSAVE10")
		self.assertEqual(apply_in_store(None, "_TSAVE10").coupon_code, "_TSAVE10")

	def test_referral_sales_partner_still_applies(self) -> None:
		make_coupon("_TSAVE10", STORE_A)
		partner = frappe.get_doc(
			{
				"doctype": "Sales Partner",
				"partner_name": "_Test Coupon Partner",
				"commission_rate": 1,
				"territory": "All Territories",
				"referral_code": "_TREF",
			}
		).insert()
		with patch(STORE_RESOLVERS[0], return_value=STORE_A), patch(STORE_RESOLVERS[1], return_value=STORE_A):
			frappe.local.shopping_cart_settings = None
			make_cart(STORE_A)
			quotation: Quotation = apply_coupon_code("_TSAVE10", "_TREF")
		self.assertEqual(quotation.referral_sales_partner, partner.name)

	# migration
	def test_patch_is_idempotent(self) -> None:
		run_coupon_patch()
		run_coupon_patch()
		self.assertIsNone(unique_code_index())
		meta = frappe.get_meta("Coupon Code")
		self.assertTrue(meta.has_field("webshop_store"))
		field = meta.get_field("coupon_code")
		self.assertEqual(field.unique if field else None, 0)
		self.assertEqual(
			frappe.db.count(
				"Property Setter",
				{"doc_type": "Coupon Code", "field_name": "coupon_code", "property": "unique"},
			),
			1,
		)

	def test_patch_drops_a_restored_unique_index(self) -> None:
		frappe.db.sql_ddl(f"ALTER TABLE `{COUPON_TABLE}` ADD UNIQUE INDEX coupon_code (coupon_code)")
		self.assertIsNotNone(unique_code_index())
		run_coupon_patch()
		self.assertIsNone(unique_code_index())
