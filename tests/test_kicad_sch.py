"""kicad-cli end-to-end test. Skipped automatically if kicad-cli isn't available."""
from __future__ import annotations

import pytest

from app.db import db
from app.importers.kicad_sch import KicadCliError, _locate_kicad_cli, import_kicad_sch
from app.models import BOMLine, Project


def _kicad_cli_available() -> bool:
    try:
        _locate_kicad_cli()
        return True
    except KicadCliError:
        return False


pytestmark = pytest.mark.skipif(not _kicad_cli_available(), reason="kicad-cli not installed")


def test_import_tiny_reflow(app, fixtures_dir):
    project = Project(name="TinyReflow")
    db.session.add(project)
    db.session.commit()

    bom = import_kicad_sch(fixtures_dir / "TinyReflowController.kicad_sch", project=project)
    lines = db.session.query(BOMLine).filter_by(bom_id=bom.id).all()

    assert len(lines) > 0, "kicad-cli returned empty BOM — check --fields / --group-by flags"
    # Power/GND symbols (ref starts with '#') must be excluded by kicad-cli itself
    for line in lines:
        if line.refdes_list:
            for ref in line.refdes_list.split(","):
                assert not ref.startswith("#"), f"Power symbol leaked into BOM: {ref}"
