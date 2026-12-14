# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (pre-orders, issue #7): a Website Item may sell while out of stock as a pre-order, with an optional date it
is expected. The product page and cards offer "Pre-order" instead of "Out of stock"; the cart's lines are flagged
(and carried to the Sales Order and Sales Invoice); checkout skips the stock check for them, and payment is the
store's normal checkout."""
