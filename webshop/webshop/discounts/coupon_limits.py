# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (coupon limits): who may use a coupon code, and how often each customer may.

A Coupon Code may name the customers it is for (``eligible_customers``) and the email addresses
(``eligible_emails``: one per line, ``*`` matching anything, as in ``*@example.com``). A document using the code
must be for one of those customers, and its contact email or its customer's email must match one of those
addresses; with both lists set, both must hold.

``maximum_use_per_customer`` on the Coupon Code limits each customer's uses of that code; on its Pricing Rule, each
customer's uses of all the rule's codes together. A use is a submitted Sales Order, or a submitted Sales Invoice
or POS Invoice not made from an order with a code of the same limit (that use is the order's); cancelled documents
and returns don't count. A consolidated Sales Invoice (POS closing merges the shift's POS Invoices into one, copying
the last one's code) is neither checked nor counted: its POS Invoices already were.

Enforced whenever a Quotation (the webshop cart's included, so a cart can't take a code its customer may not use),
Sales Order, Sales Invoice or POS Invoice with a code is validated. A document without a customer (a Quotation to a Lead) can't
use a limited code. On submit the limit's record is locked before counting, so two submissions can't both take a
customer's last use."""

import re

import frappe
from frappe import _

USE_DOCTYPES = ("Sales Order", "Sales Invoice", "POS Invoice")
INVOICE_DOCTYPES = ("Sales Invoice", "POS Invoice")


class CouponNotEligibleError(frappe.ValidationError):
	pass


class CouponLimitReachedError(frappe.ValidationError):
	pass


def enforce(doc):
	"""Throws unless ``doc`` (a Quotation, Sales Order, Sales Invoice or POS Invoice) may use its coupon code."""
	if not doc.get("coupon_code") or doc.get("is_return") or doc.get("is_consolidated"):
		return
	coupon = frappe.get_doc("Coupon Code", doc.coupon_code)
	customer = document_customer(doc)
	check_eligibility(coupon, customer, document_emails(doc, customer))

	check_limit(doc, customer, coupon.maximum_use_per_customer, ("Coupon Code", coupon.name), [coupon.name])
	if coupon.pricing_rule:
		rule_limit = frappe.db.get_value("Pricing Rule", coupon.pricing_rule, "maximum_use_per_customer")
		rule_codes = frappe.get_all(
			"Coupon Code", filters={"pricing_rule": coupon.pricing_rule}, pluck="name"
		)
		check_limit(doc, customer, rule_limit, ("Pricing Rule", coupon.pricing_rule), rule_codes)


def document_customer(doc):
	if doc.doctype == "Quotation":
		return doc.party_name if doc.quotation_to == "Customer" else None
	return doc.get("customer")


def document_emails(doc, customer):
	"""The addresses ``doc`` is for: its contact email and its customer's own, lower case."""
	emails = [doc.get("contact_email")]
	if customer:
		emails.append(frappe.db.get_value("Customer", customer, "email_id"))
	return {email.strip().lower() for email in emails if email and email.strip()}


def email_patterns(text):
	"""``eligible_emails`` as patterns: one per non-empty line, lower case."""
	return [line.strip().lower() for line in (text or "").splitlines() if line.strip()]


def email_matches(pattern, email):
	"""Whether ``email`` matches ``pattern``, where ``*`` matches anything (both lower case)."""
	regex = ".*".join(re.escape(part) for part in pattern.split("*"))
	return re.fullmatch(regex, email) is not None


def check_eligibility(coupon, customer, emails):
	customers = {row.customer for row in coupon.get("eligible_customers") or []}
	if customers and customer not in customers:
		frappe.throw(
			_("Coupon code {0} is only for certain customers.").format(frappe.bold(coupon.coupon_code)),
			CouponNotEligibleError,
			title=_("Coupon Not Eligible"),
		)
	patterns = email_patterns(coupon.get("eligible_emails"))
	if patterns and not any(email_matches(pattern, email) for pattern in patterns for email in emails):
		frappe.throw(
			_("Coupon code {0} is only for certain email addresses.").format(frappe.bold(coupon.coupon_code)),
			CouponNotEligibleError,
			title=_("Coupon Not Eligible"),
		)


def check_limit(doc, customer, limit, holder, codes):
	"""Throws when ``customer`` has used ``codes`` (whose limit ``holder``, a (doctype, name), keeps) ``limit``
	times already, not counting ``doc``. An invoice made from an order with one of ``codes`` is that order's use."""
	if not limit or source_orders(doc, codes):
		return
	if not customer:
		frappe.throw(
			_("Coupon code {0} can be used only so many times per customer: it needs a customer.").format(
				frappe.bold(doc.coupon_code)
			),
			CouponNotEligibleError,
			title=_("Coupon Not Eligible"),
		)
	if getattr(doc, "_action", None) == "submit":
		frappe.db.get_value(*holder, "name", for_update=True)
	used = customer_uses(customer, codes, exclude=doc)
	if used >= limit:
		frappe.throw(
			_(
				"Coupon code {0} can be used {1} time(s) per customer, and {2} has used it {3} time(s)."
			).format(frappe.bold(doc.coupon_code), limit, frappe.bold(customer), used),
			CouponLimitReachedError,
			title=_("Coupon Limit Reached"),
		)


def source_orders(doc, codes=None, counted=None):
	"""The submitted Sales Orders a Sales or POS Invoice ``doc`` was made from: with one of ``codes`` (None: any),
	or those ``counted`` (a function of the order names) keeps."""
	if doc.doctype not in INVOICE_DOCTYPES:
		return set()
	orders = {item.sales_order for item in doc.get("items") or [] if item.get("sales_order")}
	if not orders:
		return set()
	return counted(orders) if counted else orders_with(orders, codes)


def orders_with(orders, codes):
	"""Of ``orders``, the submitted ones with one of ``codes`` (None: any or no code)."""
	filters = {"name": ["in", list(orders)], "docstatus": 1}
	if codes is not None:
		filters["coupon_code"] = ["in", codes]
	return set(frappe.get_all("Sales Order", filters=filters, pluck="name"))


def customer_uses(customer, codes, exclude=None):
	"""How many times ``customer`` has used any of ``codes`` (None: how many orders they have placed): their
	submitted Sales Orders with one, and their submitted Sales and POS Invoices (not returns, not consolidated) with
	one not made from such an order. ``exclude`` (the document being validated) is never counted."""
	match = {} if codes is None else {"coupon_code": ["in", codes]}
	return counted_uses(customer, lambda _doctype: match, lambda orders: orders_with(orders, codes), exclude)


def rule_uses(customer, rule, exclude=None):
	"""How many times ``customer`` has had the automatic Pricing Rule ``rule``: their submitted Sales Orders and
	Sales and POS Invoices (not returns, not consolidated) it was applied to (ERPNext lists every rule it applies,
	on lines or the whole document, in the document's ``pricing_rules``), less invoices made from such an order.
	``exclude`` (the document being validated) is never counted."""
	having = {doctype: rule_documents(doctype, rule) for doctype in USE_DOCTYPES}

	def match(doctype):
		return {"name": ["in", having[doctype]]} if having[doctype] else None

	return counted_uses(customer, match, lambda orders: orders_with_rule(orders, rule), exclude)


def rule_documents(doctype, rule):
	"""The ``doctype`` documents whose ``pricing_rules`` list ``rule``, or any rule of its Promotional Scheme."""
	return frappe.get_all(
		"Pricing Rule Detail",
		filters={"parenttype": doctype, "pricing_rule": ["in", limit_rules(rule)]},
		pluck="parent",
		distinct=True,
	)


def limit_rules(rule):
	"""The Pricing Rules sharing ``rule``'s per-customer limit: a Promotional Scheme's limit is the scheme's, so
	every rule it made (one per slab), issue #5; any other rule's is its own."""
	if scheme := frappe.db.get_value("Pricing Rule", rule, "promotional_scheme"):
		return frappe.get_all("Pricing Rule", filters={"promotional_scheme": scheme}, pluck="name")
	return [rule]


def orders_with_rule(orders, rule):
	"""Of ``orders``, the submitted ones ``rule`` was applied to."""
	having = set(rule_documents("Sales Order", rule)) & set(orders)
	return orders_with(having, None) if having else set()


def counted_uses(customer, match, counted, exclude):
	"""``customer``'s (None: every customer's) submitted Sales Orders, and Sales and POS Invoices (not returns, not
	consolidated) not made from an order ``counted`` keeps, among those ``match(doctype)`` filters to (None: none of
	that doctype)."""
	found = {}
	for doctype in USE_DOCTYPES:
		filters = match(doctype)
		if filters is None:
			found[doctype] = []
			continue
		filters = {**filters, "docstatus": 1}
		if customer is not None:  # None: every customer's (a shared use limit, issue #1)
			filters["customer"] = customer
		if doctype in INVOICE_DOCTYPES:
			filters["is_return"] = 0
		if doctype == "Sales Invoice":
			filters["is_consolidated"] = 0
		names = frappe.get_all(doctype, filters=filters, pluck="name")
		found[doctype] = [name for name in names if not is_excluded(exclude, doctype, name)]
	invoices = [name for kind in INVOICE_DOCTYPES for name in not_of_orders(kind, found[kind], counted)]
	return len(found["Sales Order"]) + len(invoices)


def is_excluded(exclude, doctype, name):
	"""Whether ``name`` (of ``doctype``) is the saved document ``exclude``."""
	return exclude is not None and not exclude.is_new() and (exclude.doctype, exclude.name) == (doctype, name)


def not_of_orders(doctype, invoices, counted):
	"""Of ``invoices`` (of ``doctype``), those not made from a Sales Order ``counted`` (a function of the order
	names) keeps."""
	if not invoices:
		return invoices
	lines = frappe.get_all(
		f"{doctype} Item",
		filters={"parent": ["in", invoices], "parenttype": doctype, "sales_order": ["is", "set"]},
		fields=["parent", "sales_order"],
	)
	of_counted = counted({line.sales_order for line in lines})
	of_orders = {line.parent for line in lines if line.sales_order in of_counted}
	return [invoice for invoice in invoices if invoice not in of_orders]


def validate_coupon_code(doc):
	"""Coupon Code ``validate``: its eligible emails, one per line, lower case, each an address or pattern."""
	patterns = email_patterns(doc.get("eligible_emails"))
	invalid = [pattern for pattern in patterns if "@" not in pattern or any(c.isspace() for c in pattern)]
	if invalid:
		frappe.throw(
			_("Not an email address or pattern: {0}").format(", ".join(frappe.bold(p) for p in invalid)),
			title=_("Invalid Eligible Emails"),
		)
	doc.eligible_emails = "\n".join(dict.fromkeys(patterns)) or None
