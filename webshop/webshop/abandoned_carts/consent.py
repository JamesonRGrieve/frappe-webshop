# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (abandoned carts, issue #16): the marketing list's consent. An address joins a store's list only when its
logged-in owner ticked "Email me offers" (``subscribe_to_offers``); the Email Group Member's creation time is the
consent record. An unsubscribe (Frappe's signed link, or a global one) takes it off."""

import frappe
from frappe import _
from webshop.webshop.abandoned_carts.fields import MARKETING_FIELDS
from webshop.webshop.store import get_current_store

MEMBER = "Email Group Member"
UNSUBSCRIBE = "Email Unsubscribe"


def marketing_settings(store=None):
	"""``store``'s marketing settings, or Webshop Settings' for no store."""
	if store:
		return frappe.db.get_value("Webshop Store", store, MARKETING_FIELDS, as_dict=True) or frappe._dict()
	settings = frappe._dict()
	for field in MARKETING_FIELDS:
		settings[field] = frappe.db.get_single_value("Webshop Settings", field)
	return settings


@frappe.whitelist(allow_guest=True)
def offers_available():
	"""Whether this request's store has a marketing list, so "Email me offers" is offered."""
	return bool(marketing_settings(get_current_store()).offers_email_group)


@frappe.whitelist(methods=["POST"])
def subscribe_to_offers():
	"""The logged-in user ticked "Email me offers": their address joins this request's store's marketing list.
	Whether it is on it."""
	if frappe.session.user == "Guest":
		frappe.throw(_("Log in to get offers by email."), frappe.PermissionError)
	group = marketing_settings(get_current_store()).offers_email_group
	email = frappe.db.get_value("User", frappe.session.user, "email")
	if not (group and email):
		return False
	add_member(group, email)
	return True


@frappe.whitelist(methods=["POST"])
def withdraw_offers():
	"""The logged-in user unticked "Email me offers": their address is marked unsubscribed from this request's
	store's marketing list."""
	group = marketing_settings(get_current_store()).offers_email_group
	email = frappe.db.get_value("User", frappe.session.user, "email")
	for name in frappe.get_all(MEMBER, filters={"email_group": group, "email": email}, pluck="name"):
		frappe.db.set_value(MEMBER, name, "unsubscribed", 1)


def add_member(group, email):
	"""Puts ``email`` on ``group`` as a new consent: an address that had unsubscribed from it gets a new member
	record (its creation time the new consent) and its unsubscribe from the group is cleared. A global unsubscribe
	stays: it is the address's own choice for every list."""
	existing = frappe.db.get_value(
		MEMBER, {"email_group": group, "email": email}, ["name", "unsubscribed"], as_dict=True
	)
	if existing and not existing.unsubscribed:
		return existing.name
	if existing:
		frappe.delete_doc(MEMBER, existing.name, ignore_permissions=True)
	from_group = {"email": email, "reference_doctype": "Email Group", "reference_name": group}
	frappe.db.delete(UNSUBSCRIBE, from_group)
	member = frappe.get_doc({"doctype": MEMBER, "email_group": group, "email": email})
	return member.insert(ignore_permissions=True).name


def is_opted_in(email, group):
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


def record_unsubscribe(doc, method=None):
	"""Email Unsubscribe ``after_insert``: an unsubscribe from a marketing list (the link in its emails), or from
	everything, marks the address's membership unsubscribed."""
	filters = {"email": doc.email, "unsubscribed": 0}
	if doc.get("reference_doctype") == "Email Group" and doc.get("reference_name"):
		filters["email_group"] = doc.reference_name
	elif not doc.get("global_unsubscribe"):
		return
	for name in frappe.get_all(MEMBER, filters=filters, pluck="name"):
		frappe.db.set_value(MEMBER, name, "unsubscribed", 1)
