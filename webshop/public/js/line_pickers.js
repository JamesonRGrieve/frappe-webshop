// fork (line pickers): other apps' required choices on a cart line (the webshop_line_pickers hook). On the product
// page, add-to-cart sends the picks (templates/includes/line_pickers.html) to cart.update_cart as line_fields; in
// the cart and at checkout, a line with picks (templates/includes/cart/line_picks.html) sends them back with every
// qty, notes or remove, so only that line changes. A refusal (a ValidationError on the cart's save) is shown as
// the cart's error, never left as a frozen page.
const PICKERS_FORM_ID = "webshop-line-pickers";
const UPDATE_CART = "/api/method/webshop.webshop.shopping_cart.cart.update_cart";

/**
 * Whether `value` is a list (`Array.isArray` alone would make it `any[]`).
 * @param {unknown} value
 * @returns {value is unknown[]}
 */
function is_message_list(value) {
	return Array.isArray(value);
}

/**
 * The first message the server sent with an error, or a generic one.
 * @param {Record<string, unknown>} data
 * @returns {string}
 */
function picker_error(data) {
	const raw = data._server_messages;
	if (typeof raw === "string") {
		/** @type {unknown} */
		const messages = JSON.parse(raw);
		if (is_message_list(messages) && typeof messages[0] === "string") {
			/** @type {unknown} */
			const first = JSON.parse(messages[0]);
			if (first && typeof first === "object" && "message" in first && typeof first.message === "string") {
				return first.message;
			}
		}
	}
	return __("The cart couldn't be updated. Try again.");
}

/**
 * Posts an update_cart for `item_code` with `line_fields` (the picks as JSON) as the logged-in user.
 * @param {string} item_code
 * @param {string} qty
 * @param {string} line_fields
 * @param {string | null} notes
 * @returns {Promise<void>}
 */
async function update_picked_line(item_code, qty, line_fields, notes) {
	const body = new FormData();
	body.append("item_code", item_code);
	body.append("qty", qty);
	body.append("line_fields", line_fields);
	if (notes !== null) {
		body.append("additional_notes", notes);
	}
	const response = await fetch(UPDATE_CART, {
		method: "POST",
		body,
		headers: { Accept: "application/json", "X-Frappe-CSRF-Token": frappe.csrf_token },
	});
	if (!response.ok) {
		/** @type {Record<string, unknown>} */
		const data = await response.json();
		throw new Error(picker_error(data));
	}
}

/**
 * The picks the product page's form holds, by field; null when one is missing (the form shows which).
 * @param {HTMLFormElement} form
 * @returns {string | null}
 */
export function chosen_picks(form) {
	if (!form.reportValidity()) {
		return null;
	}
	/** @type {Record<string, string>} */
	const picks = {};
	for (const group of Array.from(form.querySelectorAll("[data-picker-field]"))) {
		const field = group.getAttribute("data-picker-field");
		const select = group.querySelector("select");
		if (field && select) {
			picks[field] = select.value;
		}
	}
	return JSON.stringify(picks);
}

// Before upstream's add-to-cart handler (bound on .page_content), so the product isn't added without its picks.
document.addEventListener(
	"click",
	(event) => {
		const form = document.getElementById(PICKERS_FORM_ID);
		const button = event.target instanceof Element ? event.target.closest(".btn-add-to-cart") : null;
		// A product with options too is added by product_options.js, which sends the picks along.
		const with_options = document.getElementById("webshop-product-options");
		if (!(form instanceof HTMLFormElement) || !(button instanceof HTMLButtonElement) || with_options) {
			return;
		}
		event.preventDefault();
		event.stopImmediatePropagation();
		const picks = chosen_picks(form);
		const error = form.querySelector(".webshop-line-pickers-error");
		if (picks === null) {
			return;
		}
		button.disabled = true;
		update_picked_line(form.getAttribute("data-item-code") || "", "1", picks, null)
			.then(() => {
				window.location.href = "/cart";
			})
			.catch((/** @type {unknown} */ failure) => {
				button.disabled = false;
				if (error) {
					error.textContent = failure instanceof Error ? failure.message : String(failure);
				}
			});
	},
	true,
);

/**
 * The cart row of `target` when its line has picks: the row, its item code and its picks; else null.
 * @param {EventTarget | null} target
 * @returns {{ row: Element, item_code: string, line_fields: string } | null}
 */
function picked_row(target) {
	const row = target instanceof Element ? target.closest("tr") : null;
	const picks = row ? row.querySelector(".webshop-line-picks") : null;
	const qty = row ? row.querySelector(".cart-qty") : null;
	if (!row || !picks || !qty) {
		return null;
	}
	return {
		row,
		item_code: qty.getAttribute("data-item-code") || "",
		line_fields: picks.getAttribute("data-line-fields") || "",
	};
}

/**
 * Sends the cart row's line with `qty` (and its notes), then reloads the cart; a refusal is shown first.
 * @param {{ row: Element, item_code: string, line_fields: string }} line
 * @param {string} qty
 */
function send_line(line, qty) {
	const notes = line.row.querySelector("textarea");
	update_picked_line(line.item_code, qty, line.line_fields, notes ? notes.value : null)
		.catch((/** @type {unknown} */ failure) => {
			frappe.msgprint(failure instanceof Error ? failure.message : String(failure));
		})
		.finally(() => {
			window.location.reload();
		});
}

// Before upstream's cart handlers (delegated on .cart-items), which send the item code alone.
document.addEventListener(
	"click",
	(event) => {
		const target = event.target instanceof Element ? event.target : null;
		const line = picked_row(target);
		if (!target || !line) {
			return;
		}
		const spinner = target.closest(".number-spinner button");
		const remove = target.closest(".remove-cart-item");
		if (!spinner && !remove) {
			return;
		}
		event.preventDefault();
		event.stopImmediatePropagation();
		const input = line.row.querySelector(".cart-qty");
		const current = Number.parseInt(input instanceof HTMLInputElement ? input.value : "0", 10) || 0;
		if (remove) {
			send_line(line, "0");
		} else if (spinner && spinner.getAttribute("data-dir") === "up") {
			send_line(line, String(current + 1));
		} else {
			send_line(line, String(Math.max(current - 1, 0)));
		}
	},
	true,
);

document.addEventListener(
	"change",
	(event) => {
		const target = event.target;
		const line = picked_row(target);
		if (!line || !(target instanceof HTMLInputElement || target instanceof HTMLTextAreaElement)) {
			return;
		}
		event.stopImmediatePropagation();
		const input = line.row.querySelector(".cart-qty");
		send_line(line, input instanceof HTMLInputElement ? input.value : "0");
	},
	true,
);
