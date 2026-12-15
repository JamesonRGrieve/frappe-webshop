# frappe-webshop (Zephyrex fork)

A soft fork of [frappe/webshop](https://github.com/frappe/webshop). It tracks upstream's `version-16` branch,
currently at upstream commit `5d14c61f` (2026-11-19), for Frappe and ERPNext v16. The fork is rebased onto new
upstream releases. Upstream files keep upstream's formatting, and new behaviour lives in new modules.

## Improvements on our main branch

- **Several stores on one site:** a Webshop Store record holds each store's company, price list, customer group,
  quotation series and checkout setup. Without a store, behaviour is unchanged from upstream.
- **Several stores per company:** cart quotations and sales orders record which store they came from. Order pages
  and payment callbacks find the store from the document.
- **Coupon codes per store:** the same code can run in two stores. A code with no store still clashes everywhere.
- **Coupon limits ERPNext can't enforce:** eligible customers and emails (with wildcards), per-customer use limits,
  and shipping discounts (free, a percentage or an amount, capped).
- **Rule limits:** who a pricing rule is for (customers, groups and their subgroups) and the most it may give.
- **Per-store order terms:** carried onto the store's cart quotation, sales order and order page.
- **A store's own listing intro:** HTML above All Products. It shows before launch too, e.g. a "coming soon" note.
- **One item in several stores:** an item can also be sold in other stores, each pricing it from its own price list.
- **Store pages under a site's route prefix:** every link to a product, category, cart or wishlist uses the path its
  store's host serves.
