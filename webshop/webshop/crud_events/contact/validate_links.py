import frappe
from frappe import _


def execute(doc, method=None):
	"""Check the new links of a website user's Contact."""
	user = frappe.session.user
	if doc.flags.ignore_permissions or frappe.db.get_value("User", user, "user_type") != "Website User":
		return

	stored = doc.get_doc_before_save()
	stored_links = {(d.link_doctype, d.link_name) for d in stored.links} if stored else set()
	for link in doc.links:
		if (link.link_doctype, link.link_name) in stored_links:
			continue
		if not frappe.db.exists(
			"Portal User", {"parenttype": link.link_doctype, "parent": link.link_name, "user": user}
		):
			frappe.throw(
				_("You are not allowed to link {0} {1}").format(_(link.link_doctype), link.link_name),
				frappe.PermissionError,
			)
