from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
from sqlalchemy import and_

from app.db import db
from app.classify import classify
from app.importers.csv_bom import BOMRow, HEADER_ALIASES, normalize_headers
from app.importers.value_norm import normalize_value
from app.models import InventoryLedger, Part, on_hand


# Digi-Key-specific header aliases (in addition to the shared set)
DK_HEADER_ALIASES: dict[str, tuple[str, ...]] = {
    **HEADER_ALIASES,
    "dk_pn": ("digikey part #", "digikey pn", "dk pn", "dk part", "part number"),
    "sales_order": ("sales order", "order number", "order #"),
    "line_index": ("index", "line", "line #"),
}


@dataclass
class DKImportResult:
    mode: str               # "snapshot" or "order_history"
    rows_read: int
    rows_applied: int       # entries actually written to ledger (skipping dupes / zero-delta)
    rows_skipped: int
    source_ref: str


def _normalize_headers_dk(columns) -> dict[str, str]:
    """Like normalize_headers but with DK-specific aliases layered in."""
    import re as _re
    normalized = {_re.sub(r"\s+", " ", c.strip().lower()): c for c in columns}
    mapping: dict[str, str] = {}
    for canonical, aliases in DK_HEADER_ALIASES.items():
        for alias in aliases:
            if alias in normalized:
                mapping[canonical] = normalized[alias]
                break
    return mapping


def detect_mode(columns) -> str:
    """Return 'order_history' if a per-order column is present; else 'snapshot'."""
    cmap = _normalize_headers_dk(columns)
    return "order_history" if "sales_order" in cmap else "snapshot"


def _file_hash(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def _row_to_bomrow(row: pd.Series, cmap: dict[str, str]) -> BOMRow | None:
    def get(key: str) -> str | None:
        col = cmap.get(key)
        if not col:
            return None
        v = row[col]
        if pd.isna(v):
            return None
        s = str(v).strip()
        return s or None

    raw_qty = get("quantity")
    try:
        qty = int(float(raw_qty)) if raw_qty is not None else 0
    except (TypeError, ValueError):
        qty = 0
    if qty <= 0:
        return None

    return BOMRow(
        refdes=None,
        value=normalize_value(get("value")),
        footprint=None,
        mpn=get("mpn"),
        manufacturer=get("manufacturer"),
        quantity=qty,
        description=get("description"),
        datasheet=None,
    )


def _upsert_part_from_dk(r: BOMRow) -> Part | None:
    """DK rows are MPN-first. If no MPN, skip — can't reconcile against BOM."""
    if not r.mpn:
        return None
    key = Part.make_identity_key(r.mpn, r.value, r.footprint)
    part = db.session.query(Part).filter(Part.identity_key == key).one_or_none()
    if part is None:
        part = Part(
            mpn=r.mpn,
            manufacturer=r.manufacturer,
            value=r.value,
            description=r.description,
            identity_key=key,
        )
        db.session.add(part)
        db.session.flush()
    else:
        for field, new in (
            ("manufacturer", r.manufacturer),
            ("description", r.description),
        ):
            if not getattr(part, field) and new:
                setattr(part, field, new)
    if not part.category:
        inferred = classify(
            description=part.description, value=part.value,
            footprint=part.footprint, mpn=part.mpn, manufacturer=part.manufacturer,
        )
        if inferred:
            part.category = inferred
    return part


def import_digikey_csv(csv_path: str | Path, mode: str | None = None) -> DKImportResult:
    """
    Import a Digi-Key CSV in one of two modes.

    - snapshot:       CSV is a consolidated parts list. For each row, write ONE ledger entry of
                      delta = (row_qty − current_on_hand). Re-importing the same file is a no-op.
    - order_history:  CSV is per-line order data. Each row → +qty ledger entry keyed by
                      (sales_order, line_index) so re-imports don't double-count.

    If mode is None, auto-detect from headers.
    """
    csv_path = Path(csv_path)
    df = pd.read_csv(csv_path, dtype=str, keep_default_na=True)
    if mode is None:
        mode = detect_mode(df.columns)

    cmap = _normalize_headers_dk(df.columns)
    rows_read = len(df)
    rows_applied = 0
    rows_skipped = 0

    if mode == "snapshot":
        source_ref = f"snapshot:{_file_hash(csv_path)}:{csv_path.name}"
        # Snapshot mode uses the file hash as source_ref so re-importing the same file is idempotent.
        # We still write per-part deltas, but use a composite source_ref so (source, source_ref) unique
        # constraint catches whole-file dupes. Per-part idempotency falls out of delta=0.
        for i, row in df.iterrows():
            r = _row_to_bomrow(row, cmap)
            if r is None:
                rows_skipped += 1
                continue
            part = _upsert_part_from_dk(r)
            if part is None:
                rows_skipped += 1
                continue

            current = on_hand(part.id)
            delta = r.quantity - current
            per_row_ref = f"{source_ref}:row{i}"
            existing = db.session.query(InventoryLedger).filter(
                and_(InventoryLedger.source == "digikey_snapshot",
                     InventoryLedger.source_ref == per_row_ref)
            ).one_or_none()
            if existing is not None:
                rows_skipped += 1
                continue
            if delta == 0:
                # Nothing to change — still insert a zero-delta entry so re-imports are visibly idempotent,
                # OR skip. We skip to keep the ledger clean.
                rows_skipped += 1
                continue
            db.session.add(InventoryLedger(
                part=part,
                delta=delta,
                source="digikey_snapshot",
                source_ref=per_row_ref,
                note=f"snapshot row {i}: set to {r.quantity} (was {current})",
            ))
            rows_applied += 1

    elif mode == "order_history":
        # Expect sales_order + line_index columns. Each (sales_order, line_index) is a unique ledger entry.
        source_ref = "order_history"
        for i, row in df.iterrows():
            r = _row_to_bomrow(row, cmap)
            if r is None:
                rows_skipped += 1
                continue
            part = _upsert_part_from_dk(r)
            if part is None:
                rows_skipped += 1
                continue

            so = str(row.get(cmap.get("sales_order", ""), "") or "").strip()
            li = str(row.get(cmap.get("line_index", ""), "") or i).strip()
            if not so:
                # Fall back to hash of file + row index so at least it's idempotent per-file.
                so = _file_hash(csv_path)
            row_ref = f"{so}:{li}"

            existing = db.session.query(InventoryLedger).filter(
                and_(InventoryLedger.source == "digikey_order",
                     InventoryLedger.source_ref == row_ref)
            ).one_or_none()
            if existing is not None:
                rows_skipped += 1
                continue

            db.session.add(InventoryLedger(
                part=part,
                delta=+r.quantity,
                source="digikey_order",
                source_ref=row_ref,
                note=f"DK order {so} line {li}",
            ))
            rows_applied += 1

    else:
        raise ValueError(f"Unknown mode: {mode!r} (expected 'snapshot' or 'order_history')")

    db.session.commit()
    return DKImportResult(
        mode=mode,
        rows_read=rows_read,
        rows_applied=rows_applied,
        rows_skipped=rows_skipped,
        source_ref=source_ref,
    )
