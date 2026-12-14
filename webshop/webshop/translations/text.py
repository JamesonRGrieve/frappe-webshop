# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (languages, issue #12): a product's and a category's own text in the request's language.

Translations are Frappe's own ``Translation`` records (source text → translated text per language), so a translator
adds them in the desk and ``_()`` finds them; the request's language is ``frappe.local.lang``, which
frappe-public-site-router sets from a Public Site's language prefix or host (its issue #4). Translated in memory for
the render only, never saved: the product page (``website_item.get_context``), the category page
(``item_group.get_context``), the listing and search cards (``ProductQuery.query``) and the cart's item names
(``templates/includes/cart/cart_items.html``), each by a marked line. Text with no Translation shows as stored."""

from frappe import _

PRODUCT_FIELDS = ("web_item_name", "item_name", "short_description", "web_long_description", "description")
CATEGORY_FIELDS = ("item_group_name", "description", "website_title")


def translated(value):
	"""``value`` in the request's language when it's text with a Translation; else as it is."""
	return _(value) if isinstance(value, str) and value.strip() else value


def translate_record(record, fields=PRODUCT_FIELDS):
	"""``record`` (a document or a dict) with its ``fields`` translated, in place; returned."""
	for field in fields:
		value = record.get(field)
		if not value:
			continue
		if isinstance(record, dict):
			record[field] = translated(value)
		else:
			record.set(field, translated(value))
	return record


def translate_rows(rows):
	"""Listing rows (dicts) with their product text translated, in place; returned."""
	for row in rows:
		translate_record(row)
	return rows


def translate_category(doc, context):
	"""An Item Group's page: its name, title and description in the request's language."""
	translate_record(doc, CATEGORY_FIELDS)
	context.item_group_name = doc.item_group_name
	context.title = translated(context.get("title"))
	return context
