from __future__ import annotations

from app.db import db
from app.importers.csv_bom import import_csv_bom, normalize_headers
from app.models import BOM, BOMLine, Part, Project


def test_header_normalizer_handles_aliases():
    cmap = normalize_headers(["Designator", "Part Value", "Package", "Qty", "Mfr Part #", "MFG"])
    assert cmap["refdes"] == "Designator"
    assert cmap["value"] == "Part Value"
    assert cmap["footprint"] == "Package"
    assert cmap["quantity"] == "Qty"
    assert cmap["mpn"] == "Mfr Part #"
    assert cmap["manufacturer"] == "MFG"


def test_import_simple_bom(app, fixtures_dir):
    project = Project(name="TestProj")
    db.session.add(project)
    db.session.commit()

    bom = import_csv_bom(fixtures_dir / "simple_bom.csv", project=project, name="simple")

    # 4 distinct parts → 4 BOMLines
    lines = db.session.query(BOMLine).filter_by(bom_id=bom.id).all()
    assert len(lines) == 4
    # Qty on the R-line equals the refdes count
    r_line = next(l for l in lines if l.part.value == "10k")
    assert r_line.quantity == 3
    assert r_line.refdes_list == "R1,R2,R3"


def test_reimport_creates_new_version(app, fixtures_dir):
    project = Project(name="P")
    db.session.add(project)
    db.session.commit()

    b1 = import_csv_bom(fixtures_dir / "simple_bom.csv", project=project, name="simple")
    b2 = import_csv_bom(fixtures_dir / "simple_bom.csv", project=project, name="simple")
    assert b1.version == 1
    assert b2.version == 2
    assert b1.id != b2.id


def test_part_identity_mpn_preferred():
    assert Part.make_identity_key("ERJ-3EKF1002V", "10k", "0603") == "mpn:ERJ-3EKF1002V"
    assert Part.make_identity_key(None, "10k", "0603") == "vf:10k|0603"
    assert Part.make_identity_key("", "10k", "0603") == "vf:10k|0603"
