from __future__ import annotations

from app.db import db
from app.importers.digikey_csv import detect_mode, import_digikey_csv
from app.models import InventoryLedger, Part, on_hand


def test_detect_mode_snapshot(fixtures_dir):
    import pandas as pd
    df = pd.read_csv(fixtures_dir / "digikey_products_snapshot.csv", nrows=1)
    assert detect_mode(df.columns) == "snapshot"


def test_detect_mode_order_history(fixtures_dir):
    import pandas as pd
    df = pd.read_csv(fixtures_dir / "digikey_order_history.csv", nrows=1)
    assert detect_mode(df.columns) == "order_history"


def test_snapshot_import_sets_on_hand(app, fixtures_dir):
    result = import_digikey_csv(fixtures_dir / "digikey_products_snapshot.csv")
    assert result.mode == "snapshot"
    assert result.rows_applied >= 1

    # FTSH-105-01-F-D was 10 units in the real CSV
    p = db.session.query(Part).filter_by(mpn="FTSH-105-01-F-D").one()
    assert on_hand(p.id) == 10


def test_snapshot_reimport_is_noop(app, fixtures_dir):
    r1 = import_digikey_csv(fixtures_dir / "digikey_products_snapshot.csv")
    before = db.session.query(InventoryLedger).count()

    r2 = import_digikey_csv(fixtures_dir / "digikey_products_snapshot.csv")
    after = db.session.query(InventoryLedger).count()

    # Second import should write zero new ledger entries (either delta=0 per row, or uq constraint hits).
    assert before == after
    assert r2.rows_applied == 0


def test_order_history_accumulates(app, fixtures_dir):
    r1 = import_digikey_csv(fixtures_dir / "digikey_order_history.csv")
    assert r1.mode == "order_history"

    p = db.session.query(Part).filter_by(mpn="ERJ-3EKF1002V").one()
    assert on_hand(p.id) == 200  # from fixture

    # Re-import must not double-count
    r2 = import_digikey_csv(fixtures_dir / "digikey_order_history.csv")
    assert r2.rows_applied == 0
    assert on_hand(p.id) == 200
