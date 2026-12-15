# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (abandoned carts, issue #16): the marketing list's consent. An address joins a store's list only when its
logged-in owner ticked "Email me offers" (``subscribe_to_offers``); the Email Group Member's creation time is the
consent record. An unsubscribe (Frappe's signed link, or a global one) takes it off."""

from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

import frappe
from frappe import _
from frappe.utils.data import cint
from webshop.webshop.abandoned_carts.fields import MARKETING_FIELDS
from webshop.webshop.store import get_current_store

if TYPE_CHECKING:
	from frappe.database.database import FieldValue
	from frappe.model.document import Document

MEMBER = "Email Group Member"
UNSUBSCRIBE = "Email Unsubscribe"


@dataclass(frozen=True)
class Marketing:
	"""A store's (or Webshop Settings') marketing list and abandoned-cart reminder settings."""

	offers_email_group: str | None = None
	abandoned_cart_reminders: int = 0
	abandoned_cart_hours: int = 0
	abandoned_cart_link_days: int = 0


def marketing_settings(store: str | None = None) -> Marketing:
	"""``store``'s marketing settings, or Webshop Settings' for no store (an unknown store: none)."""
	values: dict[str, FieldValue | None] = {}
	if store:
		row = frappe.db.get_value("Webshop Store", store, list(MARKETING_FIELDS), as_dict=True)
		values = dict(row) if row else {}
	else:
		values = {field: frappe.db.get_single_value("Webshop Settings", field) for field in MARKETING_FIELDS}
	group = values.get("offers_email_group")
	return Marketing(
		offers_email_group=str(group) if group else None,
		abandoned_cart_reminders=number(values.get("abandoned_cart_reminders")),
		abandoned_cart_hours=number(values.get("abandoned_cart_hours")),
		abandoned_cart_link_days=number(values.get("abandoned_cart_link_days")),
	)


def number(value: "FieldValue | None") -> int:
	return cint(cast("str | float | None", value))


@frappe.whitelist(allow_guest=True)
def offers_available() -> bool:
	"""Whether this request's store has a marketing list, so "Email me offers" is offered."""
	return bool(marketing_settings(get_current_store()).offers_email_group)


@frappe.whitelist(methods=["POST"])
def subscribe_to_offers() -> bool:
	"""The logged-in user ticked "Email me offers": their address joins this request's store's marketing list.
	Whether it is on it."""
	if frappe.session.user == "Guest":
		frappe.throw(_("Log in to get offers by email."), frappe.PermissionError)
	group = marketing_settings(get_current_store()).offers_email_group
	email = frappe.db.get_value("User", frappe.session.user, "email")
	if not (group and email):
		return False
	add_member(group, str(email))
	return True


@frappe.whitelist(methods=["POST"])
def withdraw_offers() -> None:
	"""The logged-in user unticked "Email me offers": their address is marked unsubscribed from this request's
	store's marketing list."""
	group = marketing_settings(get_current_store()).offers_email_group
	email = frappe.db.get_value("User", frappe.session.user, "email")
	for name in frappe.get_all(MEMBER, filters={"email_group": group, "email": email}, pluck="name"):
		frappe.db.set_value(MEMBER, name, "unsubscribed", 1)


def add_member(group: str, email: str) -> str:
	"""Puts ``email`` on ``group`` as a new consent: an address that had unsubscribed from it gets a new member
	record (its creation time the new consent) and its unsubscribe from the group is cleared. A global unsubscribe
	stays: it is the address's own choice for every list."""
	existing = frappe.db.get_value(
		MEMBER, {"email_group": group, "email": email}, ["name", "unsubscribed"], as_dict=True
	)
	if existing and not existing.get("unsubscribed"):
		return str(existing.get("name"))
	if existing:
		frappe.delete_doc(MEMBER, str(existing.get("name")), ignore_permissions=True)
	from_group = {"email": email, "reference_doctype": "Email Group", "reference_name": group}
	frappe.db.delete(UNSUBSCRIBE, from_group)
	member = frappe.get_doc({"doctype": MEMBER, "email_group": group, "email": email})
	return str(member.insert(ignore_permissions=True).name)


def is_opted_in(email: str | None, group: str | None) -> bool:
	"""Whether ``email`` is on ``group`` and hasn't unsubscribed from it, or from everything."""
	if not (email and group):
		return False
	if not frappe.db.exists(MEMBER, {"email_group": group, "email": email, "unsubscribed": 0}):
		return False
	if frappe.db.exists(UNSUBSCRIBE, {"email": email, "global_unsubscribe": 1}):
		return False
	return not frappe.db.exists(
		UNSUBSCRIBE, {"email": email, "reference_doctype": "Email Group", "reference_name": group}
	)


def record_unsubscribe(doc: "Document", _method: str | None = None) -> None:
	"""Email Unsubscribe ``after_insert``: an unsubscribe from a marketing list (the link in its emails), or from
	everything, marks the address's membership unsubscribed."""
	filters: dict[str, object] = {"email": doc.get("email"), "unsubscribed": 0}
	if doc.get("reference_doctype") == "Email Group" and doc.get("reference_name"):
		filters["email_group"] = doc.get("reference_name")
	elif not doc.get("global_unsubscribe"):
		return
	for name in frappe.get_all(MEMBER, filters=filters, pluck="name"):
		frappe.db.set_value(MEMBER, name, "unsubscribed", 1)
