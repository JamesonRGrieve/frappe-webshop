// fork (subscriptions, issue #11): a cart line's plan select (templates/includes/cart/selling_plan.html) buys
// the line once or on a selling plan, then reloads the cart with its new price.
const SET_LINE_PLAN = "/api/method/webshop.webshop.subscriptions.plans.set_line_plan";

/**
 * Puts the line of `select` on the plan it now shows; on an error shows the server's message under it.
 * @param {HTMLSelectElement} select
 */
async function set_line_plan(select) {
	const body = new FormData();
	body.append("line", select.getAttribute("data-name") || "");
	body.append("selling_plan", select.value);
	const response = await fetch(SET_LINE_PLAN, {
		method: "POST",
		body,
		headers: { Accept: "application/json", "X-Frappe-CSRF-Token": frappe.csrf_token },
	});
	if (response.ok) {
		window.location.reload();
		return;
	}
	const error = select.parentElement ? select.parentElement.querySelector(".webshop-selling-plan-error") : null;
	if (error) {
		error.textContent = __("That plan couldn't be set. Reload the cart and try again.");
	}
}

document.addEventListener("change", (event) => {
	const select = event.target;
	if (select instanceof HTMLSelectElement && select.classList.contains("webshop-selling-plan")) {
		set_line_plan(select);
	}
});
