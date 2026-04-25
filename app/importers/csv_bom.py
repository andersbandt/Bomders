from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import pandas as pd

from app.classify import classify
from app.db import db
from app.importers.value_norm import is_flag_value, looks_like_mpn, normalize_footprint, normalize_value
from app.models import BOM, BOMLine, Part, Project


HEADER_ALIASES: dict[str, tuple[str, ...]] = {
    "refdes": ("reference", "refdes", "designator", "part reference", "references", "refs"),
    "value": ("value", "part value", "val"),
    "footprint": ("footprint", "package", "pkg"),
    "mpn": ("mpn", "manufacturer pn", "manufacturer part number", "mfrpn", "mfr part #", "mfr pn", "mpn1"),
    "manufacturer": ("manufacturer", "mfr", "mfg"),
    "quantity": ("quantity", "qty"),
    "description": ("description", "desc"),
    "datasheet": ("datasheet", "datasheet url", "ds"),
    "dk_pn": ("digikey part #", "digikey pn", "dk pn", "dk part"),
}


@dataclass
class BOMRow:
    refdes: str | None
    value: str | None
    footprint: str | None
    mpn: str | None
    manufacturer: str | None
    quantity: int
    description: str | None
    datasheet: str | None


def _normalize(s: str) -> str:
    return re.sub(r"\s+", " ", s.strip().lower())


def normalize_headers(columns: Iterable[str]) -> dict[str, str]:
    """Map DataFrame column name → canonical key."""
    normalized = {_normalize(c): c for c in columns}
    mapping: dict[str, str] = {}
    for canonical, aliases in HEADER_ALIASES.items():
        for alias in aliases:
            if alias in normalized:
                mapping[canonical] = normalized[alias]
                break
    return mapping


def _refdes_count(refdes: str | None) -> int | None:
    if not refdes:
        return None
    parts = [p for p in re.split(r"[,\s]+", refdes.strip()) if p]
    return len(parts) or None


def _row_to_bom_row(row: pd.Series, cmap: dict[str, str]) -> BOMRow:
    def get(key: str) -> str | None:
        col = cmap.get(key)
        if not col:
            return None
        v = row[col]
        if pd.isna(v):
            return None
        s = str(v).strip()
        return s or None

    refdes = get("refdes")
    raw_qty = get("quantity")
    if raw_qty is not None:
        try:
            quantity = int(float(raw_qty))
        except (TypeError, ValueError):
            quantity = _refdes_count(refdes) or 1
    else:
        quantity = _refdes_count(refdes) or 1

    raw_value = normalize_value(get("value"))
    raw_mpn = get("mpn")
    # House-library BOMs often leave MPN blank and put the part identifier in Value.
    if not raw_mpn and looks_like_mpn(raw_value):
        mpn, value = raw_value, None
    else:
        mpn, value = raw_mpn, raw_value

    return BOMRow(
        refdes=refdes,
        value=value,
        footprint=normalize_footprint(get("footprint")),
        mpn=mpn,
        manufacturer=get("manufacturer"),
        quantity=quantity,
        description=get("description"),
        datasheet=get("datasheet"),
    )


def read_rows(csv_path: str | Path) -> list[BOMRow]:
    df = pd.read_csv(csv_path, dtype=str, keep_default_na=True)
    cmap = normalize_headers(df.columns)
    return [_row_to_bom_row(row, cmap) for _, row in df.iterrows()]


def upsert_part(row: BOMRow) -> Part:
    """Find-or-create a Part using identity_key (mpn-first)."""
    key = Part.make_identity_key(row.mpn, row.value, row.footprint)
    part = db.session.query(Part).filter(Part.identity_key == key).one_or_none()
    if part is None:
        part = Part(
            mpn=row.mpn,
            manufacturer=row.manufacturer,
            value=row.value,
            footprint=row.footprint,
            description=row.description,
            datasheet_url=row.datasheet,
            identity_key=key,
        )
        db.session.add(part)
        db.session.flush()
    else:
        # Fill in blanks without clobbering existing values.
        for field, new in (
            ("manufacturer", row.manufacturer),
            ("value", row.value),
            ("footprint", row.footprint),
            ("description", row.description),
            ("datasheet_url", row.datasheet),
        ):
            if not getattr(part, field) and new:
                setattr(part, field, new)

    # Auto-classify only when the category is currently empty — manual edits stick.
    if not part.category:
        inferred = classify(
            description=part.description,
            value=part.value,
            footprint=part.footprint,
            mpn=part.mpn,
            manufacturer=part.manufacturer,
        )
        if inferred:
            part.category = inferred
    return part


def import_csv_bom(csv_path: str | Path, project: Project, name: str, source_kind: str = "csv") -> BOM:
    """Create a BOM row + BOMLine rows from a CSV file. Groups by Part identity_key."""
    rows = read_rows(csv_path)
    if not rows:
        raise ValueError(f"No rows found in {csv_path}")

    existing_versions = [b.version for b in project.boms if b.name == name]
    next_version = max(existing_versions) + 1 if existing_versions else 1

    bom = BOM(
        project=project,
        name=name,
        source_path=str(csv_path),
        source_kind=source_kind,
        version=next_version,
    )
    db.session.add(bom)
    db.session.flush()

    # Group rows by part identity so a BOM with loose refdes rows collapses correctly.
    grouped: dict[int, dict] = {}
    for row in rows:
        try:
            part = upsert_part(row)
        except ValueError:
            # Row has no MPN, value, or footprint — can't identify it; skip.
            continue
        bucket = grouped.setdefault(part.id, {"part": part, "refdes": [], "qty": 0, "notes": []})
        if row.refdes:
            bucket["refdes"].append(row.refdes)
        bucket["qty"] += row.quantity

    for info in grouped.values():
        refdes_joined = ",".join(info["refdes"]) if info["refdes"] else None
        part = info["part"]
        note = None
        if is_flag_value(part.value):
            note = f"Flagged value {part.value!r} - review before ordering"
        db.session.add(BOMLine(
            bom=bom,
            part=part,
            refdes_list=refdes_joined,
            quantity=info["qty"],
            per_line_notes=note,
        ))

    db.session.commit()
    return bom
