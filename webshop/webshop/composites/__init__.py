# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fork (composite products, issue #10): a product the customer puts together from parts. Each chosen part becomes
its own selling line at its own price, the lines tied together by a composite id, so stock, Delivery Notes and Pick
Lists work on them natively; the cart, the order page and the grouped print format show them as one product."""
