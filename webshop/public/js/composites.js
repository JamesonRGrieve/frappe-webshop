// fork (composite products, issue #10): the composite product form (templates/includes/composite.html) adds
// its parts to the cart; a composite's cart row (templates/includes/cart/composite_row.html) changes or
// removes all of its lines together.
const COMPOSITES = "/api/method/webshop.webshop.composites.composite";

/**
 * POSTs `fields` to the composite `method`; throws the server's message on an error.
 * @param {string} method
 * @param {Record<string, string>} fields
 * @returns {Promise<void>}
 */
async function call_composite(method, fields) {
	const body = new FormData();
	for (const [key, value] of Object.entries(fields)) {
		body.append(key, value);
	}
	const response = await fetch(`${COMPOSITES}.${method}`, {
		method: "POST",
		body,
		headers: { Accept: "application/json", "X-Frappe-CSRF-Token": frappe.csrf_token },
	});
	if (!response.ok) {
		/** @type {Record<string, unknown>} */
		const data = await response.json();
		throw new Error(first_message(data));
	}
}

/**
 * Whether `value` is a list (`Array.isArray` alone would make it `any[]`).
 * @param {unknown} value
 * @returns {value is unknown[]}
 */
function is_list(value) {
	return Array.isArray(value);
}

/**
 * The first message the server sent with an error, or a generic one.
 * @param {Record<string, unknown>} data
 * @returns {string}
 */
function first_message(data) {
	const raw = data._server_messages;
	if (typeof raw === "string") {
		/** @type {unknown} */
		const messages = JSON.parse(raw);
		if (is_list(messages) && typeof messages[0] === "string") {
			/** @type {unknown} */
			const first = JSON.parse(messages[0]);
			if (first && typeof first === "object" && "message" in first && typeof first.message === "string") {
				return first.message;
			}
		}
	}
	return __("Something went wrong. Try again.");
}

/**
 * Adds the composite with the parts the form holds, then opens the cart; an error is shown on the form.
 * @param {HTMLFormElement} form
 */
async function add_composite(form) {
	const error = form.querySelector(".webshop-composite-error");
	if (!form.reportValidity()) {
		return;
	}
	/** @type {Record<string, string>} */
	const choices = {};
	for (const group of Array.from(form.querySelectorAll("[data-slot]"))) {
		const slot = group.getAttribute("data-slot");
		const field = group.querySelector("select");
		if (slot && field?.value) {
			choices[slot] = field.value;
		}
	}
	const qty = document.getElementById("webshop-composite-qty");
	try {
		await call_composite("add_composite_to_cart", {
			item_code: form.getAttribute("data-item-code") || "",
			choices: JSON.stringify(choices),
			qty: qty instanceof HTMLInputElement ? qty.value : "1",
		});
		window.location.href = "/cart";
	} catch (failure) {
		if (error) {
			error.textContent = failure instanceof Error ? failure.message : String(failure);
		}
	}
}

/**
 * Sets the cart's composite `composite_id` to `qty` products (0 removes it), then reloads the cart.
 * @param {string} composite_id
 * @param {string} qty
 */
async function update_composite(composite_id, qty) {
	try {
		await call_composite("update_composite", { composite_id, qty });
	} finally {
		window.location.reload();
	}
}

document.addEventListener("submit", (event) => {
	const form = event.target;
	if (form instanceof HTMLFormElement && form.id === "webshop-composite") {
		event.preventDefault();
		add_composite(form);
	}
});

document.addEventListener("change", (event) => {
	const input = event.target;
	if (input instanceof HTMLInputElement && input.classList.contains("webshop-composite-qty")) {
		update_composite(input.getAttribute("data-composite-id") || "", input.value);
	}
});

document.addEventListener("click", (event) => {
	const button = event.target instanceof Element ? event.target.closest(".webshop-remove-composite") : null;
	if (button) {
		update_composite(button.getAttribute("data-composite-id") || "", "0");
	}
});
