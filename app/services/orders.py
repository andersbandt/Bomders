from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from typing import Iterable

from app.db import db
from app.models import BOM, BOMLine, OrderLine, OrderList, Part, on_hand


@dataclass
class ShortageRow:
    part: Part
    required: int
    on_hand: int
    shortage: int


def compute_shortages(bom: BOM) -> list[ShortageRow]:
    """For each BOMLine, shortage = max(0, qty - on_hand(part))."""
    out: list[ShortageRow] = []
    for line in bom.lines:
        stocked = on_hand(line.part_id)
        short = max(0, line.quantity - stocked)
        out.append(ShortageRow(part=line.part, required=line.quantity, on_hand=stocked, shortage=short))
    return out


def generate_order_list(bom: BOM, name: str | None = None) -> OrderList:
    """Create a draft OrderList from a BOM's shortages. Only non-zero shortages become OrderLines."""
    shortages = compute_shortages(bom)
    order = OrderList(
        project_id=bom.project_id,
        name=name or f"{bom.name} v{bom.version} order",
        status="draft",
    )
    db.session.add(order)
    db.session.flush()

    for s in shortages:
        if s.shortage <= 0:
            continue
        db.session.add(OrderLine(
            order=order,
            part=s.part,
            quantity=s.shortage,
            preferred_vendor="Digi-Key" if s.part.mpn else None,
            vendor_pn=None,
        ))

    db.session.commit()
    return order


def export_digikey_csv(order: OrderList) -> str:
    """Export an OrderList as a CSV ready to paste into Digi-Key's bulk order form.

    Columns: Quantity, Customer Reference, Part Number (MPN preferred; DK PN if available via vendor_pn).
    """
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Quantity", "Customer Reference", "Part Number"])
    for line in order.lines:
        pn = line.vendor_pn or line.part.mpn or ""
        writer.writerow([line.quantity, order.name, pn])
    return buf.getvalue()
