from __future__ import annotations

import os
import platform
import shutil
import subprocess
import tempfile
from pathlib import Path

from app.importers.csv_bom import import_csv_bom
from app.models import BOM, Project


KICAD_CLI_FIELDS = "Reference,Value,Footprint,${QUANTITY},Description,Manufacturer,MPN,Datasheet"
KICAD_CLI_LABELS = "Reference,Value,Footprint,Quantity,Description,Manufacturer,MPN,Datasheet"
KICAD_CLI_GROUP_BY = "Value,Footprint,MPN"


class KicadCliError(RuntimeError):
    pass


def _locate_kicad_cli() -> str:
    """Find a kicad-cli executable, preferring Windows-native when running under WSL."""
    for name in ("kicad-cli", "kicad-cli.exe"):
        found = shutil.which(name)
        if found:
            return found

    candidate_roots: list[Path] = []
    if platform.system() == "Linux" and Path("/mnt/c").exists():
        # WSL: look at Program Files
        pf = Path("/mnt/c/Program Files/KiCad")
        if pf.exists():
            candidate_roots.append(pf)
    if platform.system() == "Windows":
        pf = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "KiCad"
        if pf.exists():
            candidate_roots.append(pf)

    for root in candidate_roots:
        for version_dir in sorted(root.iterdir(), reverse=True):
            bin_dir = version_dir / "bin"
            for fname in ("kicad-cli.exe", "kicad-cli"):
                cand = bin_dir / fname
                if cand.exists():
                    return str(cand)

    raise KicadCliError(
        "kicad-cli not found on PATH or in standard install locations. "
        "Install KiCad and verify `kicad-cli --version` works."
    )


def _check_lockfile(sch_path: Path) -> None:
    """Refuse to parse while KiCad holds the project open (prevents silent overwrite races)."""
    lock = sch_path.with_name("~" + sch_path.name + ".lck")
    if lock.exists():
        raise KicadCliError(
            f"KiCad appears to have {sch_path.name} open (lockfile present: {lock.name}). "
            "Close the project in KiCad and retry."
        )


def _to_cli_path(p: str | Path, cli: str) -> str:
    """Translate a path to the format the chosen kicad-cli expects.

    If we're running under WSL but calling the Windows kicad-cli.exe, arg paths must be Windows-style
    (C:\\...) even if the binary lives on /mnt/c/. Use `wslpath -w` to convert.
    """
    p = str(p)
    if platform.system() == "Linux" and cli.lower().endswith(".exe"):
        try:
            result = subprocess.run(["wslpath", "-w", p], capture_output=True, text=True, check=True)
            return result.stdout.strip()
        except (FileNotFoundError, subprocess.CalledProcessError):
            return p  # wslpath missing — let kicad-cli report the error
    return p


def export_bom_csv(sch_path: str | Path, out_csv: str | Path) -> None:
    """Shell out to `kicad-cli sch export bom`. Raises KicadCliError on failure."""
    sch_path = Path(sch_path)
    _check_lockfile(sch_path)

    cli = _locate_kicad_cli()
    cmd = [
        cli, "sch", "export", "bom",
        "--output", _to_cli_path(out_csv, cli),
        "--fields", KICAD_CLI_FIELDS,
        "--labels", KICAD_CLI_LABELS,
        "--group-by", KICAD_CLI_GROUP_BY,
        "--exclude-dnp",
        "--ref-range-delimiter", "",   # keep all refs comma-listed, no "R1-R5" collapsing
        _to_cli_path(sch_path, cli),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise KicadCliError(
            f"kicad-cli failed (exit {result.returncode}): {result.stderr.strip() or result.stdout.strip()}"
        )


def import_kicad_sch(sch_path: str | Path, project: Project, name: str | None = None) -> BOM:
    """End-to-end: .kicad_sch → kicad-cli CSV → BOM rows."""
    sch_path = Path(sch_path)
    if name is None:
        name = sch_path.stem

    with tempfile.TemporaryDirectory() as tmp:
        csv_path = Path(tmp) / f"{sch_path.stem}.csv"
        export_bom_csv(sch_path, csv_path)
        return import_csv_bom(csv_path, project=project, name=name, source_kind="kicad_sch")
