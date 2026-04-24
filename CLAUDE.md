# anders-bom-manager

Personal electrical BOM manager. Ingests KiCad schematics + Digi-Key CSVs, tracks a shared inventory across named projects, and generates editable order lists. Flask web UI on `127.0.0.1:5000`.

The sibling directories in `../` (BOM-Manager-master, Boms-Away-master, Eagle-BOM-Manager-master, bom_digikey_plugin, bom_manager-master, pybom-master) are **reference-only** open-source tools — most are Python 2 or use dead GUI toolkits. Pattern-match, don't port.

## Runtime — Windows-native, not WSL

The code lives under `/mnt/c/...` and Claude may run from WSL, but the target runtime is **Windows**. Use `python.exe` / `pip.exe` / `kicad-cli.exe` — never `python3` / `apt` / `curl|sh` installs in the WSL filesystem.

**No venvs.** Global install on the user's Windows Python:

```powershell
python -m pip install -r requirements.txt
```

If you catch yourself proposing `uv`, venvs, Docker, or any other isolation layer, don't — the user has explicitly rejected it.

## WSL → Windows operational gotchas

These bite on every fresh session. None are visible in the code until they break.

1. **SQLite file locks.** `instance/bom.db` is locked while `python.exe run.py` is alive. `rm -rf instance/` from bash fails "Permission denied." Recipe: `taskkill.exe /F /IM python.exe 2>&1 | head -2; sleep 1; rm -rf instance/`.
2. **`curl.exe` drops response bodies** when piping to `/tmp/…` (WSL2 interop pipe bug). Use Windows Python + stdlib `urllib` for HTTP testing. `smoke.py` is the canonical example.
3. **Unicode `print` from `python.exe`** via WSL bash crashes on arrows/emoji (cp1252). `PYTHONIOENCODING=utf-8` doesn't help through interop. Fix: `sys.stdout.reconfigure(encoding='utf-8', errors='replace')` at top of script. Already in `smoke.py`.
4. **Windows binaries need Windows paths.** `kicad-cli.exe` does NOT translate `/mnt/c/...` arguments — wrap with `wslpath -w`. Codified in `app/importers/kicad_sch.py::_to_cli_path`.

## Stack

- Python 3.13 (Windows), Flask 3, SQLAlchemy 2, Flask-Migrate, pandas
- `kicad-cli` shell-out for `.kicad_sch` parsing. **Do NOT use kiutils** — it's stale and doesn't support KiCad 10. User is on KiCad 9/10; `kicad-cli` auto-discovered from `C:\Program Files\KiCad\<ver>\bin\`.

## Layout

```
app/
  models.py              SQLAlchemy schema (Part, Project, BOM, BOMLine,
                         InventoryLedger, OrderList, OrderLine)
  db.py                  SQLAlchemy + Flask-Migrate wiring
  classify.py            Keyword-rule category classifier
  importers/
    csv_bom.py           Generic BOM CSV (flexible headers)
    kicad_sch.py         .kicad_sch → kicad-cli → csv_bom
    digikey_csv.py       DK snapshot vs order-history (auto-detected)
    value_norm.py        Value normalization helpers
  services/              bom / inventory / orders business logic
  routes/                Flask blueprints (projects, inventory, orders)
  static/, templates/
migrations/              Alembic
tests/                   pytest (68 green as of last Phase-2 close)
run.py                   Dev server entrypoint
smoke.py                 E2E driver against a live dev server
```

## Key design decisions

**Inventory is a ledger, not a counter.** `InventoryLedger` stores signed `delta` rows keyed by `(source, source_ref)`. Current on-hand = `SUM(delta)` (see `models.on_hand`). Lets DK CSV re-imports be idempotent and reversible.

**Digi-Key CSV import is dual-mode.** Auto-detected by presence of a `Sales Order` column:
- **snapshot** — reconciles ledger to match target qty (idempotent)
- **order-history** — appends new ledger rows per order (accumulates)

**Part identity is `mpn:<MPN>` if MPN is set, else `vf:<value>|<footprint>`.** See `Part.make_identity_key`. This is load-bearing — and limiting (see next).

### Known architectural limitation: BOM ↔ inventory collision

KiCad BOMs from the user's house libraries (RocketScream-style) often ship with blank MPN, so their parts key as `vf:…`. Digi-Key CSVs always have MPN, so they key as `mpn:…`. **Result: BOM parts and inventory parts rarely collide through upsert**, and the order-list generator reports most BOM lines as shortages even when the matching part is stocked.

Don't "debug" this — it's by design. Fix paths when the user wants to tackle it:
- Populate MPN on house-library symbols (authoritative source: `C:/Users/ander/OneDrive/PCB_Library/`), or
- Add a fuzzy-link / alias UI (value+footprint → MPN mapping).

### Category classifier

`app/classify.py` (~25 keyword rules) runs at import time and writes `Part.category` **only when empty**, so manual edits persist across re-imports. Parts with blank descriptions often go unclassified; footprint-prefix fallback catches most passives but not ICs.

## Testing

- **Unit**: `python -m pytest` — 68/68 green at end of Phase 2.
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
- **Phase 4 (Digi-Key API):** next. Will slot into `app/importers/` (auth + part-search + live pricing/stock). `Part` schema has room to grow (`dk_pn`, `stock_live`, `price_live`). Pictures come free from the API response.

Authoritative plan: `/home/anders/.claude/plans/structured-orbiting-moonbeam.md`.

## KiCad-side conventions (sister workspace)

The user's KiCad workspace at `C:/Users/ander/Documents/KiCAD/` has its own `CLAUDE.md` with schematic-editing gotchas — read it before touching anything schematic. House-library naming is `aaa_connector`, `aaa_discrete`, `aaa_ic`, `aaa_switch`, `aaa_etc`; Ultra Librarian parts are prefixed `ul_`. When parsing `.kicad_sch`, instance `(symbol …)` blocks hold real Footprint values; `(lib_symbols …)` templates are often blank. Refs starting with `#` are power/GND — skip for BOM.
