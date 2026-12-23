# anders-bom-manager

Personal electrical BOM manager. Ingests KiCad schematics + Digi-Key CSVs, tracks a shared inventory across named projects, and generates editable order lists. Flask web UI on `127.0.0.1:5000`.

The sibling directories in `../` (BOM-Manager-master, Boms-Away-master, Eagle-BOM-Manager-master, bom_digikey_plugin, bom_manager-master, pybom-master) are **reference-only** open-source tools — most are Python 2 or use dead GUI toolkits. Pattern-match, don't port.

## Project sources and ordering

All parts ordering is handled from this repo. **Read `docs/SOURCES.md` first for any BOM or ordering task**: it lists the KiCad project paths and the Obsidian vault that hold the BOMs and specs. Order estimates and open questions are in `docs/orders/`.

## Runtime — Linux (current), Windows (historical)

Development moved to a Linux PC. Use `python3` / `pip3`. No venvs — global install:

```bash
pip3 install -r requirements.txt
python3 run.py
```

If you catch yourself proposing venvs, Docker, or any other isolation layer, don't — the user has explicitly rejected it.

**SQLite file lock**: `instance/bom.db` is locked while the server is running. Kill it with `pkill -f run.py` or Ctrl+C before `rm -rf instance/`.

**KiCad CLI on Linux**: `kicad-cli` (no `.exe`). Auto-discovered from common paths (`/usr/bin/kicad-cli`, `/usr/local/bin/kicad-cli`). The `_to_cli_path` wrapper in `app/importers/kicad_sch.py` is a no-op on Linux (only needed for WSL→Windows path translation).

### Windows historical notes (for reference if switching back)

- Use `python.exe` / `pip.exe` / `kicad-cli.exe`
- SQLite lock: `taskkill.exe /F /IM python.exe 2>&1 | head -2; sleep 1; rm -rf instance/`
- `curl.exe` drops response bodies when piping to `/tmp/…` — use `smoke.py` (stdlib urllib) for HTTP testing
- Unicode `print` crashes on cp1252 — fix with `sys.stdout.reconfigure(encoding='utf-8', errors='replace')`
- `kicad-cli.exe` does NOT translate `/mnt/c/...` paths — wrap with `wslpath -w` (codified in `_to_cli_path`)

## Stack

- Python 3.13 (Windows), Flask 3, SQLAlchemy 2, Flask-Migrate, pandas, requests
- `kicad-cli` shell-out for `.kicad_sch` parsing. **Do NOT use kiutils** — it's stale and doesn't support KiCad 10. User is on KiCad 9/10; `kicad-cli` auto-discovered from `C:\Program Files\KiCad\<ver>\bin\`.

## Layout

```
app/
  models.py              SQLAlchemy schema (Part, Project, BOM, BOMLine,
                         InventoryLedger, OrderList, OrderLine)
  db.py                  SQLAlchemy + Flask-Migrate wiring
  classify.py            Keyword-rule category classifier
  importers/
    csv_bom.py           Generic BOM CSV (flexible headers); MPN promotion from Value field
    kicad_sch.py         .kicad_sch → kicad-cli → csv_bom
    digikey_csv.py       DK snapshot vs order-history (auto-detected)
    value_norm.py        Value + footprint normalisation; looks_like_mpn; normalize_footprint
  integrations/
    digikey/
      __init__.py        get_dk_auth() / get_dk_client() — reads instance/dk_config.json
      auth.py            DKAuth: 2-legged client_credentials; token cache → instance/dk_tokens.json
      client.py          DKClient: product_by_mpn (POST /products/v4/search/keyword),
                         list_orders (GET /orderstatus/v4/orders, paginated)
      sync.py            enrich_part(), sync_orders() — writes Part + InventoryLedger rows
  services/
    inventory.py         adjust / set_on_hand helpers
    orders.py            compute_shortages, generate_order_list (board_qty multiplier),
                         export_digikey_csv (4-col: Qty / Customer Ref / DK PN / MPN)
    matching.py          fuzzy MPN matching for order coverage (prefix + edit-distance)
  routes/
    projects.py          Projects, BOM upload/delete, BOM line inline-edit
    inventory.py         Inventory list, DK CSV upload, bulk delete (remove mode)
    orders.py            Order list/detail/delete, mark-placed, CSV export,
                         enrich_order (enriches just that order's parts, redirects back)
    digikey.py           DK status page, sync-orders, enrich-part, enrich-all
  static/, templates/
migrations/              Alembic (not yet used — schema managed via db.create_all +
                         startup ALTER TABLE in app/__init__.py)
tests/                   pytest (94 green as of v1.3)
run.py                   Dev server entrypoint
smoke.py                 E2E driver against a live dev server
```

## Key design decisions

**Inventory is a ledger, not a counter.** `InventoryLedger` stores signed `delta` rows keyed by `(source, source_ref)`. Current on-hand = `SUM(delta)` (see `models.on_hand`). Lets DK CSV re-imports be idempotent and reversible.

**BOM import never touches InventoryLedger.** `import_csv_bom` and `import_kicad_sch` create `Part` + `BOMLine` records only. The inventory list uses an INNER JOIN on `InventoryLedger` so BOM-only parts (zero stock) never pollute the inventory view.

**Digi-Key CSV import is dual-mode.** Auto-detected by presence of a `Sales Order` column:
- **snapshot** — reconciles ledger to match target qty (idempotent)
- **order-history** — appends new ledger rows per order (accumulates)

**Part identity is `mpn:<MPN>` if MPN is set, else `vf:<value>|<footprint>`.** See `Part.make_identity_key`.

**KiCad BOM import promotes MPN from Value field.** House-library symbols (aaa_*) store the part identifier in the Value field with a blank MPN column. `csv_bom._row_to_bom_row` calls `looks_like_mpn(value)` and promotes Value→MPN when appropriate, so connectors/ICs import as `mpn:…` keys instead of `vf:…`. Footprints are normalised: `Capacitor_SMD:C_0402_…` → `C_0402`, library prefixes stripped.

**Fuzzy MPN matching in order coverage.** When an order line's exact part has zero stock, `services/matching.compute_coverage` falls back to a fuzzy search across all stocked parts: prefix match (one MPN is a prefix of the other) wins over edit-distance ≤ 2. A `~MPN` badge appears on the On Hand cell when a fuzzy match is used. This handles cases like BOM having `FTSH-105-01-F-D-K` while inventory holds `FTSH-105-01-F-D`.

**Order generation uses board_qty multiplier.** `generate_order_list(bom, board_qty=N)` multiplies each BOM line quantity by N and stores `required_qty` on each `OrderLine`. The order detail page shows per-line and overall coverage bars.

### Digi-Key API

2-legged OAuth (client_credentials). Config lives in `instance/dk_config.json` (gitignored):

```json
{
  "client_id": "...",
  "client_secret": "...",
  "sandbox": false,
  "account_id": "..."
}
```

- **Product Info V4**: `POST /products/v4/search/keyword` — used by enrich-part and enrich-all to fill `dk_pn`, `dk_pn_ct`, `description`, `manufacturer`, `datasheet_url`, `stock_live`, `price_live`, and `value` (Resistance/Capacitance/Inductance from Parameters array).
- **Order Status V4**: `GET /orderstatus/v4/orders` — requires `X-DIGIKEY-Account-Id` header for 2-legged auth. Paginated at 25 orders/page. Navigates `Orders → SalesOrders → LineItems`. Falls back to DK PN when MPN is blank.
- **Cut-tape PN** (`dk_pn_ct`): extracted from `ProductVariations[].PackageType.Name` (matches "cut tape"). CSV export prefers `dk_pn_ct` → `dk_pn` → `mpn`. Always overwritten on re-enrich.
- **Enrich false-positive guard**: `product_by_mpn` requires either an exact MPN match or ≥4-char prefix overlap with the result MPN. Prevents generic values like "Red" or "FUSE" from matching random DK parts. Those words are also in `_GENERIC_VALUE_WORDS` so they never get promoted to MPN at import time.

### Category classifier

`app/classify.py` (~25 keyword rules) runs at import time and writes `Part.category` **only when empty**, so manual edits persist across re-imports. Parts with blank descriptions often go unclassified; footprint-prefix fallback catches most passives but not ICs.

## Schema migrations

No Alembic migrations exist yet. New columns are added via startup `ALTER TABLE` statements in `app/__init__.py` (inside the `db.create_all()` block, wrapped in try/except so they're no-ops on fresh DBs). Add new columns there, not via `flask db migrate`.

## Testing

- **Unit**: `python -m pytest` — 94/94 green at v1.3.
- **E2E**: `python smoke.py` against a running dev server (`python run.py` in another shell). Uses stdlib `urllib` + cookie jar, uploads real KiCad `.kicad_sch` and DK CSV, walks the happy path end-to-end. Use this to validate UI/route changes — pytest alone is not enough.

Real fixtures for smoke testing:
- `C:\Users\ander\Documents\KiCAD\Projects\TinyReflowController\…\TinyReflowController.kicad_sch` — single-sheet
- `C:\Users\ander\Documents\KiCAD\Projects\WWD\…` — hierarchical (sheets 1–4)
- `C:\Users\ander\Documents\KiCAD\Projects\DersReflowController\…\DersReflowController.kicad_sch` — 19-part board, default fixture in `smoke.py`
- `C:\Users\ander\Documents\KiCAD\DK_PRODUCTS_96445987.csv` — products-snapshot DK CSV

Before resetting DB state mid-test: `taskkill.exe /F /IM python.exe; sleep 1; rm -rf instance/` (see gotcha #1).

## Status and roadmap

- **Phase 1 (core schema + importers):** ✅ complete
- **Phase 2 (Flask UI):** ✅ complete. Projects / BOMs / inventory / orders pages with inline-edit on qty, notes, MPN, value, footprint, description, manufacturer, category. DK CSV upload with mode auto-detect. KiCad `.kicad_sch` upload via kicad-cli. Order-list generator + CSV export.
- **Phase 3 (v1 polish):** ✅ complete.
  - Digi-Key API integration (Product Info V4 + Order Status V4, 2-legged OAuth)
  - Inventory remove mode with mass-select bulk delete
  - BOM import correctly separated from inventory (INNER JOIN, no ledger pollution)
  - Board-quantity multiplier on order generation with per-line coverage bars
  - Fuzzy MPN matching on order detail (prefix + edit-distance, badge UI)
  - KiCad BOM: MPN promotion from Value field; footprint normalisation to `C_0402` etc.
  - Delete for orders and BOMs (with cascade)
  - Order sync result breakdown (added / duplicate / zero-qty / no-id)
- **Phase 3.1 (v1.1 polish):** ✅ complete.
  - Board qty input moved to order detail page (was on BOM detail); recalculates required_qty and prunes fully-covered lines
  - Order detail "Coverage" column replaced with "Qty Left" (signed int, green/red)
  - DK PN column added to inventory, order detail, and BOM detail tables with toggle button (persisted in localStorage via generic `applyCol()` in `app.js`)
  - CSV export: uses DK PN over MPN; refdes as Customer Reference; zero-qty lines excluded
  - Export CSV now opens a Bootstrap modal showing excluded lines (value + description + qty table) with two download buttons: main CSV and excluded-rows CSV for manual part-number fill-in
  - Delete orders (list + detail), delete BOMs (project + BOM detail)
  - `app/services/matching.py`: `DroppedLine` dataclass, `export_dropped_lines`, `export_dropped_csv`
- **Phase 3.2 (v1.3):** ✅ complete. First successful real-world orders placed via Digi-Key cart upload.
  - Cut-tape DK PN (`dk_pn_ct`) — extracted from `ProductVariations` on enrich; always preferred in export
  - "Export PN" column in order detail with source badge (CT / T&R / MPN / no PN) showing exactly what will land in CSV
  - "Enrich Parts" button on order detail page (enriches just that order's parts, no need to visit DK page)
  - CSV export now 4 columns: Quantity / Customer Reference / DigiKey Part Number / Manufacturer Part Number
  - Refdes ("Ref") column visible in order detail table
  - Footprint column toggleable on all three tables (order detail, inventory, BOM detail)
  - R/C/L values extracted from DK `Parameters` array and written to `Part.value` when blank
  - `_GENERIC_VALUE_WORDS` expanded: colors (red, green, blue…), fuse, wire, jumper, connector, etc.
  - `product_by_mpn` false-positive guard: ≥4-char prefix overlap required for fallback matches
  - `instance/` directory removed from git tracking (was accidentally committed early on)
- **Phase 4 (next):** candidate features:
  - Preferred-parts list: map passive value+footprint → specific DK PN (auto-fill blanks in export — key missing piece for R/C passives)
  - Fuzzy-link UI (map `vf:…` BOM parts to inventory MPNs manually)
  - Populate MPN on house-library symbols (authoritative source: `C:/Users/ander/OneDrive/PCB_Library/`)
  - Project deletion

## KiCad-side conventions (sister workspace)

The user's KiCad workspace at `C:/Users/ander/Documents/KiCAD/` has its own `CLAUDE.md` with schematic-editing gotchas — read it before touching anything schematic. House-library naming is `aaa_connector`, `aaa_discrete`, `aaa_ic`, `aaa_switch`, `aaa_etc`; Ultra Librarian parts are prefixed `ul_`. When parsing `.kicad_sch`, instance `(symbol …)` blocks hold real Footprint values; `(lib_symbols …)` templates are often blank. Refs starting with `#` are power/GND — skip for BOM.
