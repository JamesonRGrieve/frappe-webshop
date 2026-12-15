// fork (product options, issue #9): on a product page with options, add-to-cart sends them along. The
// options form is templates/includes/product_options.html; files are uploaded first, as private files. A cart
// line with options (templates/includes/cart/options_row.html) is changed or removed by its own line.
import { chosen_picks } from "./line_pickers";

const FORM_ID = "webshop-product-options";
const ADD_WITH_OPTIONS = "/api/method/webshop.webshop.product_options.options.add_to_cart_with_options";

/**
 * POSTs `body` to `url` as the logged-in user; the response's JSON.
 * @param {string} url
 * @param {FormData} body
 * @returns {Promise<Record<string, unknown>>}
 */
async function post(url, body) {
	const response = await fetch(url, {
		method: "POST",
		body,
		headers: { Accept: "application/json", "X-Frappe-CSRF-Token": frappe.csrf_token },
	});
	/** @type {Record<string, unknown>} */
	const data = await response.json();
	if (!response.ok) {
		throw new Error(server_message(data));
	}
	return data;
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
function server_message(data) {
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
	return __("Check the options and try again.");
}

/**
 * Uploads `file` as a private file; its URL.
 * @param {File} file
 * @returns {Promise<string>}
 */
async function upload(file) {
	const body = new FormData();
	body.append("file", file, file.name);
	body.append("is_private", "1");
	const data = await post("/api/method/upload_file", body);
	const message = data.message;
	if (message && typeof message === "object" && "file_url" in message && typeof message.file_url === "string") {
		return message.file_url;
	}
	throw new Error(__("The file couldn't be uploaded."));
}

/**
 * The option name → value the form holds; files are uploaded for their URL.
 * @param {HTMLFormElement} form
 * @returns {Promise<Record<string, string>>}
 */
async function chosen_options(form) {
	/** @type {Record<string, string>} */
	const chosen = {};
	for (const group of Array.from(form.querySelectorAll("[data-option]"))) {
		const name = group.getAttribute("data-option");
		const field = group.querySelector("input, select");
		if (!name || !(field instanceof HTMLInputElement || field instanceof HTMLSelectElement)) {
			continue;
		}
		if (field instanceof HTMLInputElement && field.type === "file") {
			const file = field.files?.[0];
			if (file) {
				chosen[name] = await upload(file);
			}
		} else if (field.value) {
			chosen[name] = field.value;
		}
	}
	return chosen;
}

/**
 * Adds the product with its options to the cart, then opens the cart; an error is shown on the form.
 * @param {HTMLFormElement} form
 * @param {HTMLButtonElement} button
 */
async function add_with_options(form, button) {
	const error = form.querySelector(".webshop-options-error");
	if (!form.reportValidity()) {
		return;
	}
	// fork (line pickers): another app's required choices on the same product go along as line_fields.
	const pickers = document.getElementById("webshop-line-pickers");
	const picks = pickers instanceof HTMLFormElement ? chosen_picks(pickers) : "";
	if (picks === null) {
		return;
	}
	button.disabled = true;
	try {
		const body = new FormData();
		body.append("item_code", form.getAttribute("data-item-code") || "");
		body.append("qty", "1");
		body.append("options", JSON.stringify(await chosen_options(form)));
		if (picks) {
			body.append("line_fields", picks);
		}
		await post(ADD_WITH_OPTIONS, body);
		window.location.href = "/cart";
	} catch (failure) {
		button.disabled = false;
		if (error) {
			error.textContent = failure instanceof Error ? failure.message : String(failure);
		}
	}
}

// Before upstream's add-to-cart handler (bound on .page_content), so it doesn't add the product without them.
document.addEventListener(
	"click",
	(event) => {
		const form = document.getElementById(FORM_ID);
		const target = event.target instanceof Element ? event.target.closest(".btn-add-to-cart") : null;
		if (!(form instanceof HTMLFormElement) || !(target instanceof HTMLButtonElement)) {
			return;
		}
		event.preventDefault();
		event.stopPropagation();
		add_with_options(form, target);
	},
	true,
);

const UPDATE_LINE = "/api/method/webshop.webshop.product_options.options.update_option_line";

/**
 * Sets the cart line `line` (one with options) to `qty` (0 removes it), then reloads the cart.
 * @param {string} line
 * @param {string} qty
 */
async function update_option_line(line, qty) {
	const body = new FormData();
	body.append("line", line);
	body.append("qty", qty);
	try {
		await post(UPDATE_LINE, body);
	} finally {
		window.location.reload();
	}
}

document.addEventListener("change", (event) => {
	const input = event.target;
	if (input instanceof HTMLInputElement && input.classList.contains("webshop-option-qty")) {
		update_option_line(input.getAttribute("data-line") || "", input.value);
	}
});

document.addEventListener("click", (event) => {
	const button = event.target instanceof Element ? event.target.closest(".webshop-remove-option-line") : null;
	if (button) {
		update_option_line(button.getAttribute("data-line") || "", "0");
	}
});
