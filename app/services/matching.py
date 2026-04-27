from __future__ import annotations

from dataclasses import dataclass
from sqlalchemy import func, select

from app.db import db
from app.models import InventoryLedger, Part
from app.importers.value_norm import fp_size, normalize_value


def _levenshtein(a: str, b: str) -> int:
    if len(a) < len(b):
        a, b = b, a
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for ca in a:
        curr = [prev[0] + 1]
        for j, cb in enumerate(b):
            curr.append(min(prev[j + 1] + 1, curr[j] + 1, prev[j] + (ca != cb)))
        prev = curr
    return prev[-1]


def _match_type(norm: str, cand: str) -> str | None:
    """Return match type string if the two normalised MPNs are fuzzy-equivalent, else None."""
    short, long_ = (norm, cand) if len(norm) <= len(cand) else (cand, norm)
    if long_.startswith(short):
        return "prefix"
    if _levenshtein(norm, cand) <= 2:
        return "edit"
    return None


@dataclass
class CoverageLine:
    on_hand: int
    required: int
    pct: int
    fuzzy_mpn: str | None = None
    fuzzy_match_type: str | None = None


def compute_coverage(lines) -> list[CoverageLine]:
    """Coverage for each order line, with fuzzy-MPN fallback when direct stock is zero."""
    from app.models import on_hand as _on_hand

    # One query: all stocked parts that have an MPN.
    oh_sub = (
        select(InventoryLedger.part_id, func.sum(InventoryLedger.delta).label("total"))
        .group_by(InventoryLedger.part_id)
        .subquery()
    )
    stocked: list[tuple[Part, int]] = [
        (p, int(t))
        for p, t in db.session.execute(
            select(Part, oh_sub.c.total)
            .join(oh_sub, oh_sub.c.part_id == Part.id)
            .where(Part.mpn.isnot(None))
            .where(oh_sub.c.total > 0)
        ).all()
    ]

    result = []
    for line in lines:
        oh = _on_hand(line.part_id)
        req = line.required_qty or line.quantity
        fuzzy_mpn = None
        fuzzy_match_type = None

        if oh == 0:
            if line.part.mpn:
                fm = _fuzzy_find(line.part.mpn, line.part_id, stocked)
                if fm:
                    fuzzy_part, oh, fuzzy_match_type = fm
                    fuzzy_mpn = fuzzy_part.mpn
            elif line.part.value:
                fm = _value_fp_find(line.part.value, line.part.footprint, line.part_id, stocked)
                if fm:
                    fuzzy_part, oh, fuzzy_match_type = fm
                    fuzzy_mpn = fuzzy_part.mpn

        pct = min(100, round(oh / req * 100)) if req else 100
        result.append(CoverageLine(
            on_hand=oh, required=req, pct=pct,
            fuzzy_mpn=fuzzy_mpn, fuzzy_match_type=fuzzy_match_type,
        ))

    return result


def _value_fp_find(
    value: str, footprint: str | None, exclude_id: int, stocked: list[tuple[Part, int]]
) -> tuple[Part, int, str] | None:
    """Find a stocked MPN part whose normalized value+footprint matches a vf: BOM part."""
    norm_val = normalize_value(value)
    if not norm_val:
        return None
    bom_size = fp_size(footprint)

    for part, oh in stocked:
        if part.id == exclude_id:
            continue
        if not part.value:
            continue
        if normalize_value(part.value) != norm_val:
            continue
        # Value matches — check footprint size if both sides have it.
        part_size = fp_size(part.footprint)
        if bom_size and part_size and bom_size != part_size:
            continue
        match_type = "value+fp" if (bom_size and part_size) else "value"
        return (part, oh, match_type)

    return None


def _fuzzy_find(
    mpn: str, exclude_id: int, stocked: list[tuple[Part, int]]
) -> tuple[Part, int, str] | None:
    norm = mpn.upper().strip()
    best: tuple[Part, int, str] | None = None
    best_priority = 999

    for part, oh in stocked:
        if part.id == exclude_id:
            continue
        cand = part.mpn.upper().strip()
        if cand == norm:
            continue
        mtype = _match_type(norm, cand)
        if mtype is None:
            continue
        priority = 0 if mtype == "prefix" else 1
        if priority < best_priority:
            best_priority = priority
            best = (part, oh, mtype)

    return best
