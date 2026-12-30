# Handoff: a working cart

Written 2026-12-30 from a KiCad session. Nothing here is built yet. Read `CLAUDE.md` first.

## Goal

One always-open cart for "I want to order this at some point". Add a part the moment you decide on it, from the web page or from a Claude session in another repo. Quantity can wait.

**The case that prompted it:** while picking a flash chip for WWD v3, the user settled on a part and had nowhere to put it:

| Field | Value |
|---|---|
| MPN | `GD5F1GM7UEYIGR` (GigaDevice, 1 Gb SPI NAND, 8 x 6 mm) |
| Vendor / PN | Digi-Key, `1970-GD5F1GM7UEYIGRCT-ND` (cut tape) |
| Quantity | not decided, 3 to 5 suggested |
| For | WWD v3, first one goes on board SN1 |
| Note | Replaces MT29F2G01ABAGDWB ($19.63). Needs a driver change. Alternative: `W25N01KVZEIR` at LCSC |
| Seen 2026-12-30 | $8.91 for 1, $8.288 for 10, 4,789 in stock |

Use it as the acceptance test.

## Before starting: uncommitted work on the Ubuntu PC

`~/Documents/GitHub/Bomders` on Ubuntu has finished-looking but uncommitted work from 2026-12-23: a Mouser client, a `PartOffer` table, `app/services/offers.py` (strict MPN matching, cheapest in stock), `tests/test_offers.py`, and edits to `CLAUDE.md`, `models.py`, `routes/orders.py` and `orders/detail.html`.

- The cart should reuse it, and both change `models.py`. Ask the user to review and commit it first, then build on top.
- Don't discard it or rewrite it. It isn't in the Windows clone or on GitHub.

`instance/bom.db` is tracked in git, so the cart syncs by commit and push. It's a binary file and can't be merged: pull before adding to the cart, and don't edit it on two machines at once.

## What exists

- `Cart` / `CartLine`, `routes/carts.py`, `templates/carts/`: import a Digi-Key cart CSV, edit lines inline, refresh prices, export CSV. There is no way to create a cart or add a line by hand.
- `OrderList`: generated from a BOM. Leave it alone.
- `Part`: has live Digi-Key price and stock. `on_hand(part_id)` gives the inventory count.

### Bug to fix first

`refresh_prices()` in `routes/carts.py` reads `StandardPricing` and `DigiKeyProductNumber` from the top level of the product. The V4 keyword search returns them inside `ProductVariations[]`. In 217 products fetched on 2026-12-30, neither was ever at the top level. As a result:

- price breaks are never saved (0 lines in the database have any), so "Price Break" is always empty
- the Digi-Key part number never matches, so it takes `results[0]`, which can be a different part
- `UnitPrice` is the quantity-1 price, so larger quantities are overpriced

`_parse_product()` in `digikey/sync.py` also reads `DigiKeyProductNumber` from the top level, so `Part.dk_pn` doesn't get filled. `_extract_cut_tape_pn()` is correct.

Fix: pick the matching variation (cut tape by default), use its breaks, and never fall back to `results[0]` without an exact MPN match. `services/offers.py` may already cover most of this.

## What to build

### 1. The open cart

- Add `carts.status`: `open`, `ordered`, or empty for the existing imported carts. Exactly one cart is `open`, named "Next order", created on first use.
- New `cart_lines` columns: `part_id` (nullable), `vendor`, `vendor_url`, `project` (free text), `added_at`.
- Add columns through the `ALTER TABLE` list in `app/__init__.py`, not Alembic. Test it on a copy of `bom.db`, not only on a fresh database.

### 2. Quantity "not decided"

`cart_lines.quantity` is `NOT NULL`, and SQLite can't relax that without rebuilding the table. Use **0 = not decided**:

- shown as "TBD", not 0
- `patch_cart_line` currently forces a minimum of 1: allow 0 and blank
- left out of the total, stock warnings and vendor CSV, with a visible count ("2 lines have no quantity")

### 3. Adding a part

One service function, `add_to_cart(...)`, used by all of these:

- **Web:** an "Add part" form on the cart page (MPN required, everything else optional), and an "Add to cart" button on each inventory row
- **Command line:** for Claude sessions in other repos, working whether or not the server is running:

  ```
  python cart.py add GD5F1GM7UEYIGR --vendor Digi-Key --project "WWD v3" --note "for SN1 first"
  python cart.py add W25N01KVZEIR --vendor LCSC --url https://... --price 4.72 --qty 5
  python cart.py list
  python cart.py set GD5F1GM7UEYIGR --qty 5
  python cart.py remove GD5F1GM7UEYIGR
  ```

  Print one clear line per action and exit non-zero on failure. Add `--json` to `list`.

Rules:

- **Must work offline.** Save the line first, then try the price lookup. A failed lookup is a warning, never a lost line.
- **No duplicates.** The same MPN and vendor returns the existing line and says so. It doesn't silently add to the quantity.
- **Exact MPN only.** If the lookup finds a near match, keep what was typed and warn. One letter can mean a 1.8 V part instead of 3.3 V: that mistake already put a wrong flash chip on a WWD board.
- **Say what is already owned:** "2 on hand".
- **No inventory changes.** The cart never writes to `InventoryLedger`. Stock arrives through the existing Digi-Key order sync, so writing it here would count parts twice.

### 4. The cart page

Reuse `carts/detail.html`. Group lines by vendor with a subtotal each, and show on-hand count, project, note, and how old the price is. Digi-Key and Mouser prices come from the APIs. LCSC and others are typed in by hand.

### 5. Ordering

- **Export per vendor:** the Digi-Key CSV has only Digi-Key lines with a quantity, and lists what was left out.
- **"Mark ordered" per vendor:** moves those lines to a cart named like "Digi-Key 2026-12-30" with status `ordered`. TBD lines and other vendors stay in the open cart.

## Not in scope

- Placing real orders, or logging in to a vendor
- Pushing to the Digi-Key web cart by API (CSV upload already works)
- An LCSC price API
- Merging carts with `OrderList`

## Done when

1. `python cart.py add GD5F1GM7UEYIGR --project "WWD v3"` with no quantity puts the part in the open cart as TBD, with the exact Digi-Key cut-tape number, price and stock.
2. Running it again doesn't create a second line.
3. With the network off, the add still works and says the price is missing.
4. Setting the quantity to 10 in the browser uses the 10-piece price ($8.288 on 2026-12-30, so $82.88), not $8.91.
5. The Digi-Key CSV leaves out TBD and LCSC lines, and the page says so.
6. "Mark ordered" for Digi-Key moves only those lines. Inventory counts don't change.
7. The two existing imported carts still open and look the same.
8. Existing tests pass (94 on the Windows clone, more on Ubuntu), with new tests for each rule above. Mock the vendor APIs. Then run `smoke.py`.

Work on a copy of `instance/bom.db` until step 7 passes: it holds the real inventory.

When finished, add the part above to the real cart, document `cart.py` in `CLAUDE.md`, and delete this file.

## Order of work

Fix the price bug, then the open cart with `cart.py add` and `list`, since that alone covers the main need. The web form, vendor grouping and "Mark ordered" can follow.
