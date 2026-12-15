# frappe-webshop (soft fork) — Agent Operating Guide

Rebasable soft fork of [frappe/webshop](https://github.com/frappe/webshop). `upstream` =
frappe/webshop, `origin` = JamesonRGrieve/frappe-webshop. The fork's working branch is
**`version-16`** (tracks `upstream/version-16`, matching the production bench's Frappe/ERPNext
v16). Rebase it onto new upstream `version-16` releases; never reformat upstream files.

## Why the fork exists

Upstream Webshop has exactly one store per Frappe site: `Webshop Settings` is a singleton
(one company, price list, customer group, quotation series, checkout/payment setup). One
ERPNext instance here hosts several separate businesses (they share the instance for asset
transfers), each needing its own public store on its own domain. The fork adds **multiple
stores per site**.

## Architecture (fork additions)

- **`Webshop Store`** (new doctype, `webshop/webshop/doctype/webshop_store/`): the per-business
  fields of Webshop Settings (`STORE_FIELDS` in `store.py`: company, price_list,
  default_customer_group, quotation_series, save_quotations_as_draft, enable_checkout,
  payment_success_url, payment_gateway_account, show_price, hide_price_for_guest,
  show_stock_availability, allow_items_not_in_stock, show_quantity_in_website,
  show_contact_us_button, order_terms). `listing_intro` (HTML Editor, not a Settings field, so not in
  `STORE_FIELDS`) is the store's own HTML above its `/all-products` listing (`www/all-products`; e.g. a "coming
  soon" note and an enquiry form), shown also while the store is disabled (`store.get_request_store_any()`), so a
  store can say "coming soon" before launch. It is `ignore_xss_filter` (Frappe would otherwise strip its script)
  and rendered unescaped, so it holds only trusted content. `order_terms` (the store's own text, e.g. how to ship a unit in) is put on the store's cart
  quotations' `terms` by `store.apply_store_terms()` (new carts and place_order; never over terms already
  set), so the cart, the quotation, the sales order and the post-checkout order page all show it. One store per company (orders/payment requests find their store by
  company). Validation reuses `WebshopSettings.validate_price_list_exchange_rate` on an overlaid
  copy. Global behaviour (filters, search index, variants, wishlist, reviews, products per page)
  stays in Webshop Settings.
- **`webshop/webshop/store.py`** (new): `get_current_store()` asks the **`webshop_store_resolver`**
  hook (a callable registered by another app, returning the store name for the current request or
  None; JamesonRGrieve/frappe-public-site-router implements it by host). `overlay_store()` copies
  Webshop Settings and applies a store's fields; `get_store_settings()` / `get_company_store_settings()`
  return the overlaid copy for the request / for a company. No resolver, no request, or no store →
  Webshop Settings unchanged (exact upstream behaviour). `is_multi_store()` = any enabled store.
- **`Website Item.webshop_store`** (new Link field): which store sells the item.
- **`Website Item.additional_stores`** ("Also Sold In", child `Website Item Store`, new doctype): further stores
  that also sell the item (operator 2026-11-23: a part may list in several stores). `store.store_website_items(store)`
  is a store's item set (its own + those listing it), `store.sells_in_store(item, store)` the one check; every
  store-scoped path below goes through them. Each store prices the item from its own price list (the store's
  `price_list` via `overlay_store`), so a seller that wants one price everywhere writes it to each store's list.
- **Store-scoped coupon codes.** `Coupon Code.webshop_store` (custom Link field, optional; empty =
  every store) makes `coupon_code` unique **per store** instead of site-wide.
  `store.scope_coupon_codes_to_stores()` (after_install + patch `scope_coupon_codes_to_stores`,
  idempotent) adds the field, a Property Setter `unique=0` on `coupon_code`, and drops ERPNext's DB
  unique index on it. `crud_events/coupon_code/validate_store_unique` (Coupon Code `validate`)
  enforces (coupon_code, webshop_store) uniqueness, raising `frappe.UniqueValidationError`; a code
  with no store clashes with the same code on any store. `coupon_name` (the record name) stays
  globally unique, so per-store duplicates need distinct names (the importer uses `<code> - <ABBR>`).
  `store.coupon_store_filters(store)` = the codes a store's cart may apply (its own + store-less).
- **Discount limits** (`webshop/webshop/discounts/`, card 405): what ERPNext's pricing doesn't enforce,
  so mirrored discounts (frappe-idempotent-importer) keep their source's limits. Fields are custom
  fields on ERPNext's records (`discounts/fields.py`, after_install + patch `add_discount_limits`,
  idempotent); child tables are the fork's `Webshop Coupon Customer` / `Webshop Shipping Discount
  Rule|Zone|Item` doctypes.
  - `coupon_limits`: Coupon Code `eligible_customers`, `eligible_emails` (one per line, `*` wildcard;
    matched against the document's `contact_email` and its customer's `email_id`; both lists set → both
    must hold) and `maximum_use_per_customer`; Pricing Rule `maximum_use_per_customer` (coupon-based rules
    only: all the rule's codes together). A use = a submitted Sales Order, or a submitted Sales Invoice
    or POS Invoice (not a return) not made from a submitted order with a code of the same limit; cancelled
    documents don't count. A consolidated Sales Invoice (POS closing copies the last POS Invoice's code onto
    it) is neither checked nor counted. Enforced on `validate` of Quotation (the cart's too), Sales Order,
    Sales Invoice and POS Invoice (issue #3); on
    submit the Coupon Code / Pricing Rule row is locked (`for_update`) before counting. No customer (a
    Quotation to a Lead) + a limit → refused.
  - `shipping`: Pricing Rule `shipping_discount` (Free Shipping | Percentage | Amount),
    `shipping_discount_value`, `_cap`, `max_shipping_charge`, limited to `shipping_discount_rules`
    (Shipping Rules), `_zones` (country, optional state of the shipping address) and `_items` (items +
    their variants, item groups + subgroups: only the share those items bring = charge less the same
    Shipping Rule's charge for the other lines alone; on a Table Rate or Carrier Rate rule (erpnext-shipping) that
    charge comes from the `shipping_rule_charge_for_lines` hook, `(rule, doc, lines) -> amount` in company currency,
    FDM ruling 2026-12-15, and without the hook an item-limited discount there is refused, never priced at the
    rule's `shipping_amount`). A rule gives it exactly when ERPNext applies the
    rule: listed in an item's `pricing_rules`, or a Transaction rule selected by ERPNext's own
    `get_other_conditions` + qty/amount + dynamic-condition filters; coupon rules only with their code;
    rule currency = document currency. The largest of several is given (never summed).
    `WebshopShippingRule.add_shipping_rule_to_tax_table` writes the charge row already discounted, so
    every total (cart, Quotation, Sales Order, Sales Invoice) carries it.
  - `rule_limits` (card 407; patch `add_rule_limits`, the same `add_discount_limit_fields`): Pricing Rule
    eligibility — `eligible_customers` + `eligible_customer_groups` (a segment: listed customers, or customers
    of a listed group or a group under one), `excluded_customer_groups` (child `Webshop Discount Customer
    Group`), `new_customers_only`, `minimum_customer_orders` (orders counted as `coupon_limits` counts uses,
    `customer_uses(customer, None)`; an invoice's own order isn't an earlier one; Customer locked on submit),
    an automatic rule's `maximum_use_per_customer` (issue #2; patch `add_automatic_rule_limits`: a use is a
    submitted order or invoice whose `pricing_rules` table, ERPNext's record of every rule it applied, lists it,
    `coupon_limits.rule_uses`; a rule taken off a document is dropped from that table too; Pricing Rule locked on
    submit). A **Promotional Scheme** has the same eligibility fields and `maximum_use_per_customer` (issue #5; patch
    `add_promotional_scheme_limits`): Pricing Rule `validate` copies them onto every rule the scheme makes
    (`copy_scheme_limits`; ERPNext re-saves them on each scheme save), and the limit counts documents any of the
    scheme's rules was applied to (`coupon_limits.limit_rules`; the Promotional Scheme locked on submit) —
    and discount limits on price rules: `maximum_discount_amount` (all its lines together, or its transaction
    discount), `spread_discount_amount` (once, across its lines by amount), `maximum_discounted_qty` +
    `discounted_qty_order` (Cheapest First | Dearest First | Each Line; issue #6, patch
    `cap_discounted_qty_on_every_rule`: on a transaction percentage rule the discount is its percentage of those units,
    `cap_transaction_discount`; on a free-item rule at most that many free units, `cap_free_items`), `fixed_price_set_qty|price|order|
    repeat`. A spread amount or sets zero the rule's own discount (ERPNext takes it off each unit and refuses a
    negative total before the hook runs). Enforced on `validate` of Quotation, Sales Order and Sales Invoice
    after ERPNext's pricing (which re-prices on every validate): an ineligible coupon rule refuses the code
    (`CouponNotEligibleError`, the cart too); an ineligible automatic rule is taken off (its line discount,
    others on the line reapplied with `apply_price_discount_rule`; its free items; its transaction discount);
    limits rewrite each line's per-unit `discount_amount` (rounded down) and the totals and payment schedule
    are recalculated. Applied rules are found as ERPNext selects them (`applied`: lines' `pricing_rules`,
    transaction rules via `get_other_conditions`), shared with `shipping`.

- **Catalog mode** (`webshop/webshop/catalog_mode/`, issue #8): Website Item `catalog_only` (custom field,
  after_install + patch `add_catalog_mode`). `catalog.mark_catalog_only` sets `catalog_only` on the product info
  (product page) and on each listing card (`ProductQuery.add_display_details`); the add-to-cart template and the
  card JS then show no add-to-cart, and the item page offers the contact-us button instead. A variant without its
  own Website Item follows its template. `catalog.refuse_catalog_items` (Quotation `validate`) refuses it in a cart.
- **Pre-orders** (`webshop/webshop/preorders/`, issue #7): Website Item `allow_preorder` + `preorder_available_on`,
  selling lines (Quotation, Sales Order, Sales Invoice Item) `is_preorder` + `preorder_available_on` (patch
  `add_preorders`). An allowing stock item with none in its website warehouse sells as a pre-order
  (`preorder.is_preorder`): marked like catalog mode, "Pre-order" shown instead of "Out of stock", add-to-cart
  allowed; `flag_preorder_lines` (Quotation `validate`) flags cart lines, the mapper carries the flag on;
  `place_order` skips the stock check for a flagged line. Payment is the store's normal checkout.
- **Shipment tracking** (`webshop/webshop/shipment_tracking/`, issue #14): no new doctype. `tracking.document_shipments`
  finds the submitted ERPNext Shipments carrying a Sales Order's, Sales Invoice's or Delivery Note's goods (Shipment
  Delivery Note rows → Delivery Notes → `against_sales_order`; an invoice's lines' order and Delivery Note). The order
  page shows them (`templates/includes/order/shipments.html`: carrier, service, tracking number linked to
  `tracking_url`, status). For emails, Jinja method `webshop_shipments(doctype, name)`: in a Notification,
  `{% set shipments = webshop_shipments(doc.doctype, doc.name) %}{% include "webshop/templates/includes/order/shipments.html" %}`.

- **Discount conditions** (`discounts/rule_conditions.py`, issue #1; patch `add_discount_conditions`, child doctypes
  `Webshop Discount Item` and `Webshop Discount Schedule`): Pricing Rule `shared_use_limit` (every customer together,
  `customer_uses(None, …)` / `rule_uses(None, …)`), `discount_schedule` (weekday + hours on the document's date; dated
  today, the current time), `required_shipping_rules` / `required_shipping_zones`, `exclusive_discount` (only the
  highest-priority exclusive rule stays), `stop_further_rules` (lower-priority rules go), `excluded_items` (items with
  variants, item groups with subgroups; a transaction rule's discount is then of the other lines). Run by
  `crud_events/sales_document/enforce_rule_limits` before `rule_limits`. A coupon rule failing one refuses the code;
  an automatic one is taken off. Not enforced (stays held in the importer): "excluded sale items", groups beside a
  rule's items, and conditions the source gives only as its own text.

- **Abandoned carts** (`webshop/webshop/abandoned_carts/`, issue #16; patch `add_abandoned_carts`): commercial email
  under CASL. Webshop Store (and, for carts of no store, Webshop Settings as custom fields) `offers_email_group` (the
  store's marketing list, an Email Group), `abandoned_cart_reminders` (off by default), `abandoned_cart_hours` (24),
  `abandoned_cart_link_days` (7). Consent (`consent.py`): an address joins the list only when its logged-in owner
  ticks the unchecked "Email me offers" box (checkout: `templates/includes/cart/place_order.html`; sign-up: injected
  into Frappe's form by `public/js/offers_opt_in.js`, joined at the account's first logged-in page); the Email Group
  Member's creation time is the consent record, unticking withdraws, never added automatically. An `Email Unsubscribe`
  of the list or a global one marks the member unsubscribed (`record_unsubscribe`, after_insert) and is honoured by
  `is_opted_in` and Frappe's queue. `reminders.send_reminders` (hourly): each open cart with items, untouched for the
  hours and not older than that plus the link days, of an opted-in address, gets one email (the Email Template
  Webshop Settings names, see **Customer emails**; Frappe's signed unsubscribe for the Email Group) and is marked
  `Quotation.abandoned_cart_reminded_on`. The link `reminders.restore_cart?token=` (cart|expiry|HMAC with the site's
  encryption key) makes the cart the logged-in owner's current one (a guest logs in first).

- **Returns** (`webshop/webshop/returns/`, issue #13; doctypes `Webshop Return Request` + `Webshop Return Request
  Item`): the order page (`templates/includes/order/returns.html`, Jinja method `webshop_returns`) lists a Sales Order's
  requests and links `/return-request?order=` (`www/return-request`, a plain form posting to
  `returns.portal.request_return`; the logged-in owner only, by the order's portal permission). A line returns at most
  its delivered qty less what other requests not Rejected ask (`returns.returnable_lines`). Status Requested →
  Approved | Rejected → Received → Refunded, lines fixed once approved. **Received** makes the return Delivery Notes
  (restock; against the order's submitted Delivery Notes, oldest first, each at most what ERPNext's
  `make_return_doc` leaves to return), **Refunded** the credit notes (return Sales Invoices, `update_stock` 0); their
  names are recorded on the request. An order invoiced with `update_stock` and no Delivery Note can't be restocked
  this way (refused, nothing to return).

- **Product options** (`webshop/webshop/product_options/`, issue #9; patch `add_product_options`; doctypes `Webshop
  Product Option` (Select | Text | Date | File, flat or percentage price), `Webshop Product Option Value` (a choice and
  its price), `Website Item Product Option` (Website Item `product_options`, Table MultiSelect; a variant without its
  own Website Item takes its template's)). The product page (`templates/includes/product_options.html`, included in
  `item_add_to_cart.html`; Jinja `webshop_product_options`) shows them; `public/js/product_options.js` catches
  add-to-cart before upstream's handler, uploads files as private and posts `options.add_to_cart_with_options` (checks:
  a listed choice, a date, text ≤ 500, a File the logged-in customer uploaded as private, within the option's size and
  types; the file is attached to the cart). The cart holds a line per configuration: the same choices again add to that
  line's qty (`same_configuration`), other choices make a new line, which needs Selling Settings `allow_multiple_items`
  (else `refuse_repeated_item` refuses it by name, as composites do). A line with options isn't upstream's
  (`composites.fields.is_upstream_line`), so upstream's item-code `update_cart` leaves it alone; the cart shows it on
  its own row (`includes/cart/options_row.html`, Jinja `webshop_line_choices`), whose qty and remove post
  `options.update_option_line` (by line). Selling lines (Quotation, Sales Order, Sales Invoice Item) keep `webshop_options` (JSON with each choice's
  price), `webshop_options_rate` (per unit) and `webshop_options_base_rate` (price list rate before options):
  `before_validate` adds the options to the Price List Rate once (and lists them in the description), `validate` puts
  them back if a fixed-rate pricing rule replaced it; a cart line of an item with a required option needs it. A line
  with options is priced from its price list rate (a typed rate is recalculated).

- **Composite products** (`webshop/webshop/composites/`, issue #10; patch `add_composites`; child doctype `Webshop
  Composite Choice` = Website Item `composite_choices`: slot, item, qty per product, required). Not Product Bundles:
  ERPNext's `make_packing_list` rebuilds `packed_items` from the bundle on every validate (Quotation, Sales Order,
  Delivery Note), so per-order picks wouldn't survive a save (FDM ruling (c), 2026-12-14). Each picked part is its own
  selling line at its own price (a Website Item the store sells), tied by `webshop_composite_id` +
  `webshop_composite_item` + `webshop_composite_unit_qty`; stock, Delivery Notes and Pick Lists work natively. The
  product page (`templates/includes/composite.html`, Jinja `webshop_composite_slots`; `public/js/composites.js`)
  posts `composite.add_composite_to_cart`; the cart row (`includes/cart/composite_row.html`) sets the quantity or
  removes it with `update_composite`. `keep_groups_whole` (before_validate) drops the rest of a group a draft lost a
  line of; `refuse_bare_composites` keeps the composite's own Item out of the cart; upstream `update_cart` leaves
  composite lines alone (`composites.fields.is_upstream_line`, marked lines). The cart, the order page
  (`includes/order/composite_line.html`) and the "Webshop Grouped Quotation / Sales Order / Sales Invoice" print
  formats (`templates/print/grouped_order.html`) show a composite as one row (`webshop_composite_group`).
  A part also on its own cart line, or in a second composite, is the same item on several lines: ERPNext refuses that
  ("entered multiple times") unless Selling Settings `allow_multiple_items` is on, so a store selling composites
  turns it on (the tests do, with `change_settings`). The app never sets it (a site-wide selling policy, FDM
  2026-12-15); without it `refuse_repeated_items` refuses such an add by naming the setting.

- **Subscriptions** (`webshop/webshop/subscriptions/`, issue #11; patch `add_subscriptions`; doctypes `Webshop Selling
  Plan` (a label on an ERPNext Subscription Plan: its item, interval and price) and `Website Item Selling Plan` (Website
  Item `selling_plans`, Table MultiSelect; a plan counts only for its own item)). The product page lists them
  (`templates/includes/selling_plans.html`, Jinja `webshop_selling_plans`); the cart line picks one
  (`includes/cart/selling_plan.html`, `public/js/selling_plans.js` → `plans.set_line_plan`). A line with
  `webshop_selling_plan` is priced at the plan's rate for one period by ERPNext's `get_plan_rate` (`before_validate`,
  put back in `validate`). FDM rulings 2026-12-14: the order pays period 1, so the Sales Order's `on_submit` starts one
  ERPNext Subscription per plan line one interval after the order date (`start_subscriptions`; generated at the
  beginning of each period, invoices submitted; the line keeps `webshop_subscription`, the Subscription
  `webshop_sales_order`); renewals are ERPNext's own invoices, and a submitted renewal invoice of a webshop
  subscription gets a Delivery Note to the order's address via ERPNext's Sales Invoice → Delivery Note mapping
  (`deliver_renewal`), so billing stays single. FDM 2026-12-15: it is submitted when every stock line's quantity is in
  its warehouse (`short_lines`, Bin `actual_qty`; a refused submit is undone to a savepoint, `submit_note`); otherwise
  it stays a draft and a ToDo for the Stock User role names the short lines (`ask_stock_users`). Cancelling the order
  cancels its subscriptions. **Options on a plan line** (FDM 2026-12-15): priced at the plan's rate plus the options'
  surcharge on it (`price_lines` sets the options' base to the plan's rate, so both hooks agree); the Subscription
  gets a second plan row for the surcharge, a Subscription Plan of the non-stock `Webshop Options Surcharge` Item
  (made on demand) at that rate, found again by item, rate, currency and interval (`rate_plan`). **A composite on a
  plan**: the composite's own Item lists the plans (`plan_item`, Jinja `webshop_plan_item`); the composite's cart row
  picks one for all of its lines (`set_line_plan`); each part keeps its own price, all parts share the plan
  (`check_line`), and its one Subscription has a plan row per part at the rate paid (`subscription_rows`).

- **Languages** (`webshop/webshop/translations/`, issue #12, with frappe-public-site-router #4, which sets
  `frappe.local.lang` from a Public Site's language prefix or host). Product and category text comes from Frappe's
  own `Translation` records in the request's language (`text.translated` = `_()`), in memory for the render only: the
  product page (`website_item.get_context`), the category page (`item_group.get_context`), the listing/search cards
  (`ProductQuery.query`) and the cart's item names (`cart_items.html`), each a marked line. `store.language_price_list`:
  a `webshop_price_list_resolver` hook (the router: the price list of the request's language row) replaces the store's
  price list in `get_store_settings`, so a language can sell in its own currency. FDM 2026-12-15 (v1 limit lifted):
  the variant selector's attribute names and values (`variant_selector.utils.get_attributes_and_values` →
  `text.translate_attribute`: `label` and `value_labels`, read by marked lines of `item_configure.js`; the values
  themselves still select), and through `_()` in the templates the order page's (`order_macros.html`), return form's,
  composite rows' and grouped print formats' item names and the product cards' titles (`macros.html`). The
  specifications table and the category filters already pass their text through `_()`.
- **Customer emails** (`webshop/webshop/emails/`, issue #12; patch `add_email_templates`): Email Templates shipped as
  fixtures (`fixtures/email_template.json`: `Webshop Abandoned Cart`, `Webshop Order Confirmation`), chosen in
  Webshop Settings (`abandoned_cart_email_template`, default the fixture; `order_confirmation_email_template`, empty =
  no confirmation) and rendered by `mail.render` under `print_language` in the document's ERPNext `language`, so `_()`
  in them finds Translation records. A cart takes the Public Site language of the request it is saved on
  (`remember_language`, Quotation `before_validate`, from psr's `flags.public_site_language`), and the order mapped
  from it keeps it. `send_order_confirmation` (Sales Order `on_submit`): a `Shopping Cart` order with a contact email
  is confirmed by the chosen template through Frappe's queue. The cart reminder (`abandoned_carts.reminders.remind`)
  renders its template the same way.

- **Line pickers** (`webshop/webshop/line_pickers/`, FDM 2026-12-15; the webshop never imports the picker apps, e.g.
  frappe-bookings): hook `webshop_line_pickers`, dotted paths each `fn(item_code) -> list[{"field", "label",
  "options": [{"value", "label", "disabled"}]}]` (a list, so a seat can follow a date). The product page shows a
  required select per picker above Add to Cart (`templates/includes/line_pickers.html`, Jinja `webshop_line_pickers`;
  `public/js/line_pickers.js`). `cart.update_cart(..., line_fields=)` (marked lines) takes the picks as a JSON dict:
  only fields some picker of the item declared, each answered with an option that isn't disabled
  (`picked_values`; a removal takes the values as they are). A line matches on item and picks (`picked_lines`,
  `kept_lines`), so two dates are two lines and qty 0 removes only that line; a second line of the item needs
  `allow_multiple_items`, else refused by name (`refuse_second_pick`). The picks are the line's own fields (the picker
  app's custom field, e.g. `bk_occurrence`); the cart, options rows and order page show each option's label
  (`includes/cart/line_picks.html`, Jinja `webshop_line_picks`, `webshop_line_fields` for the JS, which sends them
  back with every qty, notes or remove of that row). A product with options too is added by `add_to_cart_with_options`
  with the same `line_fields`. A ValidationError from the picker app's checks on the cart's save is shown as the
  cart's error (the product form's error line; a message on the cart page), never a frozen page.

- **Cart item checks** (`webshop/webshop/cart_checks/`, FDM 2026-12-15; the webshop never imports the checking apps,
  e.g. frappe-compliance's age-restricted items): hook `webshop_cart_item_checks`, dotted paths each
  `fn(item_code, **kwargs) -> str | None` (the reason the item can't be bought online, or None), given `cart` (the
  cart Quotation) and `customer` (its Customer, None for a Lead's). `refuse_items` (Quotation `validate`, `Shopping
  Cart` orders only) runs every check on every line and throws the first message with its row, so adding to the cart
  (`update_cart` saves) and checkout (`place_order` submits) are both refused, shown as the cart's error.

## Where it diverges from upstream (in place, guarded, `# fork (multi-store)` / `# fork (discount limits)` comments)

| Upstream site | Change |
|---|---|
| `webshop_settings.get_shopping_cart_settings()` | returns `get_store_settings(...)` — the single seam every cart path reads |
| `shopping_cart/cart.py` | `get_cart_quotation`, `place_order`, `apply_cart_settings`, `get_party` read through `get_shopping_cart_settings()`; `_get_cart_quotation` scopes the reused draft cart to the store's company and creates new carts with the store's company/series; `apply_coupon_code` looks codes up among the cart's store's and store-less codes only (no store → store-less only, i.e. upstream on a single-store site) |
| `product_data_engine/query.py` `ProductQuery.__init__` | store-overlaid settings + a `name in store_website_items(store)` filter |
| `templates/pages/product_search.py` | SQL search (`webshop_store` or an `additional_stores` row) and Redisearch results (`store_website_items`) filtered to the store |
| `website_item.WebsiteItem.get_context` | a product the store doesn't sell (`sells_in_store`) → `PageDoesNotExistError`; multi-store → `no_cache` |
| `override_doctype/item_group.ItemGroup.get_context` | multi-store → `no_cache` |
| `crud_events/quotation/validate_shopping_cart_items` | cart lines must be Website Items the store sells (`sells_in_store`) |
| `crud_events/price_list/check_impact_on_cart` | currency change re-validates stores using the price list |
| `override_doctype/payment_request` | success URL + gateway account from the selling company's store |
| `templates/pages/order.py` | `enabled_checkout` from the order company's store; `# fork (shipment tracking)`: `context.shipments` (and `order.html` includes the section) |
| `website_item.json` | `webshop_store` and `additional_stores` fields (+ `modified` bump so migrate syncs them) |
| ERPNext `Coupon Code` (not edited; customised from here) | `webshop_store` custom field, `coupon_code` unique → per-store (Property Setter + dropped index + validate hook); eligibility + per-customer limit fields, eligible emails normalised on validate |
| ERPNext `Pricing Rule` (not edited; customised from here) | per-customer limit, shipping discount, eligibility and discount-limit fields, validated (`crud_events/pricing_rule`); enforced on selling documents (`crud_events/sales_document/enforce_rule_limits`) |
| ERPNext `Shipping Rule` (not edited; `override_doctype_class`) | `override_doctype/shipping_rule.WebshopShippingRule`: charge row less the shipping discount |
| `shopping_cart/product_info.py`, `product_data_engine/query.py`, `templates/generators/item/item_add_to_cart.html` + `item_inquiry.html`, `public/js/product_ui/grid.js` + `list.js` | `# fork (catalog mode)`: mark catalog-only items; no add-to-cart for them, contact-us instead. `# fork (pre-orders)`: mark pre-orders; "Pre-order" and add-to-cart for them (and `cart.place_order` skips their stock check) |
| `hooks.py` | the overrides and `doc_events` above (Quotation, Sales Order, Sales Invoice, Pricing Rule, Coupon Code) |
| `public/js/product_ui/list.js` `get_item_details`, `grid.js` `get_card_body_html` | `# fork (storefront)`: the public product cards print no item group and no item code (back-office data on a marketing page, operator 2026-12-10); the product page's own Item Code line is unchanged |

**Invariant:** Frappe's rendered-page cache is keyed by route only (`frappe.website.utils.cache_html`),
so any page whose content depends on the store must be `no_cache` in multi-store mode, or one
store's HTML is served on another store's host.

## Testing

`bench --site <site> run-tests --app webshop --module webshop.webshop.doctype.webshop_store.test_webshop_store`
(several stores per item: `...webshop_store.test_website_item_stores`)
(real DB, ERPNext test fixtures); store-scoped coupons: `...webshop_store.test_coupon_code_store`;
discount limits: `webshop.webshop.discounts.test_coupon_limits`, `...discounts.test_shipping_discounts`,
`...discounts.test_rule_limits`.
Host → store end-to-end tests live in frappe-public-site-router.

**The gate** is `tools/ci.sh`, the released ratchet reference (frappe-new-home-warranty bacfe46, card 207; its tools,
the shared frappe/erpnext stubs in `tools/types/python` and the workflow copied verbatim), with only the knobs set,
run on every push by `.forgejo/workflows/ci.yml` (Forgejo Actions; push `gate/<full sha>`). Every site test runs,
upstream's whole suite included, as the no-regression check; then install, migrate twice and uninstall. Its soft-fork
knobs: `LINT_PATHS` lists the files the fork added, `KNOWN_UPSTREAM_FAILURES` is empty (an entry needs evidence from
upstream's own base on the same image), `FRONTEND_DIR` is off, and `UPSTREAM_BASE` (the merge-base with
upstream/version-16, card 240) makes the ratchets (`tools/ratchet.py`, `.ratchet-baseline.json`) and the 100% coverage
floor measure only the fork's own lines: every line of a file the fork added, the changed lines of an upstream file
(operator, 2026-12-14: "only diffed code gets checked"). `UPSTREAM_BASE` moves only in the commit that merges
upstream. A new fork module goes into `LINT_PATHS` in the commit that adds it, and each fork
doctype carries its generated field block with a schema test (`webshop/tests/schema.py`). Each fork patch is imported by its dotted module name in a test
(`from webshop.patches.<patch> import execute`), or the gate fails `PATCH_UNTESTED`.
Tests that patch the store resolver patch both names in `STORE_RESOLVERS` (`test_coupon_code_store`), and that
module imports `crud_events.quotation.validate_shopping_cart_items` before any patch: Frappe imports doc_event
modules lazily and that one binds `get_current_store` by name, so a first import inside a patch keeps the mock for
good and leaks a store into every later test (upstream's cart tests then fail "not sold in this store").
Also run upstream's suite to prove no regression with no stores defined. ERPNext's test bootstrap needs a
fresh site (`bench new-site … --install-app erpnext --install-app payments --install-app webshop`, no setup
wizard): on a set-up site it fails creating its master data. A bench: frappe-idempotent-importer's
`tests/e2e/bench.sh` (`WEBSHOP_REPO` = this checkout) stands one up in podman.
