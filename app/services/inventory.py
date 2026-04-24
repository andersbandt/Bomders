from __future__ import annotations

from app.db import db
from app.models import InventoryLedger, Part, on_hand


def adjust(part: Part, delta: int, note: str | None = None, source_ref: str | None = None) -> InventoryLedger:
    """Manual inventory adjustment (+ or −)."""
    entry = InventoryLedger(
        part=part,
        delta=delta,
        source="manual",
        source_ref=source_ref,
        note=note,
    )
    db.session.add(entry)
    db.session.commit()
    return entry


def set_on_hand(part: Part, target: int, note: str | None = None) -> InventoryLedger | None:
    """Adjust to a target on-hand count. Returns None if already at target."""
    current = on_hand(part.id)
    delta = target - current
    if delta == 0:
        return None
    return adjust(part, delta, note=note or f"set to {target} (was {current})")
