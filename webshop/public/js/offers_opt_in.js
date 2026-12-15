// fork (abandoned carts, issue #16): the unchecked "Email me offers" box at checkout and sign-up. Ticking it
// is the only way an address joins the store's marketing list (CASL consent); unticking it at checkout
// withdraws that.
const OPT_IN_KEY = "webshop_offers_opt_in";
const OPT_IN_BOX = "webshop-offers-opt-in";
const CONSENT = "webshop.webshop.abandoned_carts.consent";

/** Whether the "Email me offers" box is on the page and ticked. */
function opt_in_ticked() {
	const box = document.getElementById(OPT_IN_BOX);
	return box instanceof HTMLInputElement && box.checked;
}

/** The logged-in user (Frappe's user_id cookie), or "Guest". */
function session_user() {
	const cookie = document.cookie.split("; ").find((part) => part.startsWith("user_id="));
	return cookie ? decodeURIComponent(cookie.slice("user_id=".length)) : "Guest";
}

/** Checkout (the cart's place-order card renders the box): ticking joins the list, unticking withdraws. */
function bind_checkout_box() {
	$(`#${OPT_IN_BOX}`).on("change", () => {
		frappe.call({
			method: `${CONSENT}.${opt_in_ticked() ? "subscribe_to_offers" : "withdraw_offers"}`,
			type: "POST",
		});
	});
}

/** Sign-up: a new account isn't logged in yet, so a ticked box is kept for its address, which joins the list
 * once it is logged in (subscribe_after_signup). */
function add_signup_box() {
	const form = $(".form-signup");
	if (!form.length || form.find(`#${OPT_IN_BOX}`).length) {
		return;
	}
	// In a JS file an uninferred type argument is `any`, so the answer's type is named here.
	/** @type {Promise<boolean>} */
	const offered = frappe.xcall(`${CONSENT}.offers_available`);
	offered.then((available) => {
		if (!available) {
			return;
		}
		form.find(".page-card-body").append(
			`<label class="flex items-center gap-2 text-p-sm mb-0">
				<input type="checkbox" id="${OPT_IN_BOX}">
				<span>${__("Email me offers")}</span>
			</label>`,
		);
		form.on("submit", () => {
			const field = document.getElementById("signup_email");
			const email = field instanceof HTMLInputElement ? field.value.trim().toLowerCase() : "";
			if (email && opt_in_ticked()) {
				localStorage.setItem(OPT_IN_KEY, email);
			}
		});
	});
}

/** The account that ticked the box at sign-up, now logged in, joins the list. */
function subscribe_after_signup() {
	const email = localStorage.getItem(OPT_IN_KEY);
	if (!email || session_user().toLowerCase() !== email) {
		return;
	}
	frappe.xcall(`${CONSENT}.subscribe_to_offers`).then(() => localStorage.removeItem(OPT_IN_KEY));
}

$(document).ready(() => {
	bind_checkout_box();
	add_signup_box();
	subscribe_after_signup();
});
