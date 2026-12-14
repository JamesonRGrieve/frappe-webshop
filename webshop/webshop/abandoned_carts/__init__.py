# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (abandoned carts, issue #16): reminders of carts left without ordering, as commercial email under CASL.

Off by default (a store setting, or Webshop Settings' for carts of no store). Sent only to addresses on the store's
marketing list (an Email Group), which an address joins only by ticking "Email me offers" at checkout or sign-up
(never automatically; the Email Group Member's creation time is the consent record). Each reminder carries Frappe's
signed unsubscribe link, which takes the address off that list; a global unsubscribe is honoured too. A cart is
reminded of once, with a signed link that restores it and expires."""
