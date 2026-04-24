# anders-bom-manager

Personal electrical BOM (bill of materials) manager.

- Imports KiCad `.kicad_sch` (via `kicad-cli`) and generic BOM CSVs
- Tracks a shared inventory across multiple projects using a ledger (signed deltas, idempotent re-imports)
- Ingests Digi-Key CSVs in two modes: **products snapshot** (reconcile) and **order history** (accumulate)
- Generates editable order lists from `BOM − inventory`
- Flask web UI

## Install (one-time)

Requires Windows Python 3.13+ and KiCad 10+ (for `kicad-cli`, auto-discovered).

From a Windows PowerShell prompt:

```powershell
cd C:\Users\ander\OneDrive\Code\python\BOM_manager\anders-bom-manager
python -m pip install -r requirements.txt
```

Verify:

```powershell
python -m pytest
```

## Run the web UI

```powershell
python run.py
```

Browse to http://localhost:5000.

## Layout

```
app/
  models.py              SQLAlchemy schema
  db.py                  SQLAlchemy + Flask-Migrate wiring
  importers/
    csv_bom.py           generic BOM CSV (flexible headers)
    kicad_sch.py         .kicad_sch → kicad-cli → csv_bom
    digikey_csv.py       DK snapshot vs order-history (auto-detected)
  services/
    bom.py, inventory.py, orders.py
  routes/                Flask blueprints
migrations/              Alembic
tests/                   pytest
run.py                   dev server entrypoint
```
