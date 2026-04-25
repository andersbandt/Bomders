from __future__ import annotations

from app.db import db
from app.importers.csv_bom import import_csv_bom
from app.importers.digikey_csv import import_digikey_csv
from app.models import OrderLine, Project
from app.services.orders import compute_shortages, export_digikey_csv, generate_order_list


def test_shortages_with_no_inventory(app, fixtures_dir):
    project = Project(name="P")
    db.session.add(project)
    db.session.commit()

    bom = import_csv_bom(fixtures_dir / "simple_bom.csv", project=project, name="simple")
    shortages = compute_shortages(bom)

    # Every BOM line is a shortage because inventory is empty.
    assert all(s.shortage == s.required for s in shortages)
    assert sum(s.shortage for s in shortages) == 3 + 1 + 1 + 1


def test_order_list_excludes_covered_parts(app, fixtures_dir):
    project = Project(name="P")
    db.session.add(project)
    db.session.commit()

    # Put 100 of the 10k resistor on hand (BOM only needs 3)
    import_digikey_csv(fixtures_dir / "digikey_order_history.csv")
    bom = import_csv_bom(fixtures_dir / "simple_bom.csv", project=project, name="simple")
    order = generate_order_list(bom)

    mpns_needed = {ol.part.mpn for ol in order.lines}
    # 10k resistor covered by the 200 on hand from the fixture
    assert "ERJ-3EKF1002V" not in mpns_needed
    # Samtec header — fixture has 5 on hand, BOM needs 1 → covered
    assert "FTSH-105-01-F-D" not in mpns_needed
    # 100n cap not in inventory → should be in order
    assert "C1608X7R1H104K080AA" in mpns_needed


def test_order_list_partial_stock(app, fixtures_dir):
    """If inventory partially covers a line, order only the shortfall."""
    project = Project(name="P")
    db.session.add(project)
    db.session.commit()

    # Seed a single +2 ledger entry for the 10k resistor manually (BOM wants 3)
    bom = import_csv_bom(fixtures_dir / "simple_bom.csv", project=project, name="simple")
    from app.models import Part, InventoryLedger
    part = db.session.query(Part).filter_by(mpn="ERJ-3EKF1002V").one()
    db.session.add(InventoryLedger(part=part, delta=2, source="manual", source_ref="seed"))
    db.session.commit()

    order = generate_order_list(bom)
    r_line = next(ol for ol in order.lines if ol.part.mpn == "ERJ-3EKF1002V")
    assert r_line.quantity == 1  # 3 needed − 2 on hand


def test_csv_export_shape(app, fixtures_dir):
    import csv, io
    project = Project(name="P")
    db.session.add(project)
    db.session.commit()
    bom = import_csv_bom(fixtures_dir / "simple_bom.csv", project=project, name="simple")
    order = generate_order_list(bom)

    result = export_digikey_csv(order)
    rows = list(csv.reader(io.StringIO(result.csv_text)))
    assert rows[0] == ["Quantity", "Customer Reference", "DigiKey Part Number", "Manufacturer Part Number"]
    for qty, ref, pn, mpn in rows[1:]:
        assert int(qty) > 0
        assert pn  # non-empty
        assert ref  # refdes or order name, never blank
