# SPDX-License-Identifier: AGPL-3.0-or-later
"""Languages (fork, issue #12) against a real test site: product and category text taken from Frappe's Translation
records in the request's language (documents and listing rows, in place), text with none left as stored, and the
price list a ``webshop_price_list_resolver`` hook names replacing the store's."""

from typing import TYPE_CHECKING, cast
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.translate import clear_cache
from webshop.webshop import store
from webshop.webshop.translations import text

if TYPE_CHECKING:
	from webshop.webshop.store import StoreSettings


def settings_with(price_list: str) -> StoreSettings:
	"""Unsaved Webshop Settings selling from ``price_list``."""
	return cast("StoreSettings", frappe.get_doc({"doctype": "Webshop Settings", "price_list": price_list}))


LANGUAGE = "fr"
SOURCE = "_Test Webshop Lamp"
TRANSLATION = "_Test Lampe"


class TestTranslations(FrappeTestCase):
	language: str

	def setUp(self) -> None:
		frappe.set_user("Administrator")
		self.language = frappe.local.lang
		translation = {"language": LANGUAGE, "source_text": SOURCE, "translated_text": TRANSLATION}
		frappe.get_doc({"doctype": "Translation", **translation}).insert()
		clear_cache()
		frappe.local.lang = LANGUAGE

	def tearDown(self) -> None:
		frappe.local.lang = self.language
		frappe.db.rollback()
		clear_cache()

	def test_a_rows_text_is_translated(self) -> None:
		rows = [{"web_item_name": SOURCE, "short_description": "untranslated", "item_code": SOURCE}]
		text.translate_rows(rows)
		row = rows[0]
		self.assertEqual((row["web_item_name"], row["short_description"]), (TRANSLATION, "untranslated"))
		self.assertEqual(rows[0]["item_code"], SOURCE, "only the text fields")
		self.assertIsNone(text.translated(None))
		self.assertEqual(text.translated("  "), "  ")

	def test_a_documents_text_is_translated(self) -> None:
		doc = frappe.get_doc({"doctype": "Item Group", "item_group_name": SOURCE})
		context = {"title": SOURCE}
		text.translate_category(doc, context)
		self.assertEqual(
			(doc.get("item_group_name"), context["item_group_name"], context["title"]), (TRANSLATION,) * 3
		)

	def test_the_language_price_list_replaces_the_stores(self) -> None:
		settings = settings_with("Standard Selling")
		with (
			patch.object(store.frappe, "get_hooks", return_value=["resolver"]),
			patch.object(store.frappe, "get_attr", return_value=lambda: "_Test Price List France"),
		):
			self.assertEqual(store.language_price_list(settings).price_list, "_Test Price List France")
		with (
			patch.object(store.frappe, "get_hooks", return_value=["resolver"]),
			patch.object(store.frappe, "get_attr", return_value=lambda: None),
		):
			self.assertEqual(store.language_price_list(settings).price_list, "_Test Price List France")
		self.assertEqual(store.language_price_list(settings_with("A")).price_list, "A")

	def test_the_variant_selectors_labels(self) -> None:
		attribute: dict[str, object] = {"attribute": SOURCE, "values": [SOURCE, "_Test Untranslated"]}
		text.translate_attribute(attribute)
		self.assertEqual(attribute["label"], TRANSLATION)
		labels = {SOURCE: TRANSLATION, "_Test Untranslated": "_Test Untranslated"}
		self.assertEqual(attribute["value_labels"], labels)
		self.assertEqual(attribute["values"], [SOURCE, "_Test Untranslated"], "the values still select")
		self.assertEqual(text.translate_attribute({"attribute": SOURCE})["value_labels"], {})
