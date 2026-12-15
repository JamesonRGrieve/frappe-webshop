# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (languages, issue #12): a product's and a category's own text in the request's language.

Translations are Frappe's own ``Translation`` records (source text → translated text per language), so a translator
adds them in the desk and ``_()`` finds them; the request's language is ``frappe.local.lang``, which
frappe-public-site-router sets from a Public Site's language prefix or host (its issue #4). Translated in memory for
the render only, never saved: the product page (``website_item.get_context``), the category page
(``item_group.get_context``), the listing and search cards (``ProductQuery.query``) and the cart's item names
(``templates/includes/cart/cart_items.html``), each by a marked line. Text with no Translation shows as stored.

FDM 2026-12-15 (#12's v1 limit lifted): also the variant selector's attribute names and values
(``translate_attribute``, labels only), and by ``_()`` in the templates: the order page's, return form's, composite
rows' and grouped print formats' item names, the product cards' titles, and the shop's emails (``emails.mail``). The
specifications table and the category filters already pass their text through ``_()``."""

from collections.abc import MutableMapping
from typing import Any, cast, overload

from frappe import _
from frappe.model.document import Document

PRODUCT_FIELDS = ("web_item_name", "item_name", "short_description", "web_long_description", "description")
CATEGORY_FIELDS = ("item_group_name", "description", "website_title")
type Record = Document | MutableMapping[str, Any]


@overload
def translated(value: str) -> str: ...


@overload
def translated[V](value: V) -> V | str: ...


def translated(value: object) -> object:
	"""``value`` in the request's language when it's text with a Translation; else as it is."""
	return str(_(value)) if isinstance(value, str) and value.strip() else value


def translate_record[R: Record](record: R, fields: tuple[str, ...] = PRODUCT_FIELDS) -> R:
	"""``record`` (a document or a dict) with its ``fields`` translated, in place; returned."""
	for field in fields:
		value = record.get(field)
		if not value:
			continue
		if isinstance(record, Document):
			record.set(field, translated(value))
		else:
			record[field] = translated(value)
	return record


def translate_rows[R: MutableMapping[str, Any]](rows: list[R]) -> list[R]:
	"""Listing rows (dicts) with their product text translated, in place; returned."""
	for row in rows:
		translate_record(row)
	return rows


def translate_attribute[A: MutableMapping[str, Any]](attribute: A) -> A:
	"""A variant selector's attribute (``attribute`` and its ``values``) with the labels it shows in the request's
	language: ``label`` for its name, ``value_labels`` (value → text) for its values. The values themselves stay as
	stored, since they select the variant."""
	attribute["label"] = translated(attribute.get("attribute"))
	values = cast("list[str]", attribute.get("values") or [])
	attribute["value_labels"] = {value: translated(value) for value in values}
	return attribute


def translate_category[C: MutableMapping[str, Any]](doc: Document, context: C) -> C:
	"""An Item Group's page: its name, title and description in the request's language."""
	translate_record(doc, CATEGORY_FIELDS)
	context["item_group_name"] = doc.get("item_group_name")
	context["title"] = translated(context.get("title"))
	return context
