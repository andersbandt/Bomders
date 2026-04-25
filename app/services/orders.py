from __future__ import annotations

import csv
import io
from dataclasses import dataclass

from app.db import db
from app.models import BOM, OrderLine, OrderList, Part, on_hand


@dataclass
class ShortageRow:
    part: Part
    required: int   # BOM qty × board_qty
    on_hand: int
    shortage: int   # max(0, required - on_hand)


def compute_shortages(bom: BOM, board_qty: int = 1) -> list[ShortageRow]:
    out: list[ShortageRow] = []
    for line in bom.lines:
        required = line.quantity * board_qty
        stocked = on_hand(line.part_id)
        out.append(ShortageRow(
            part=line.part,
            required=required,
            on_hand=stocked,
            shortage=max(0, required - stocked),
        ))
    return out


def generate_order_list(bom: BOM, name: str | None = None, board_qty: int = 1) -> OrderList:
    board_qty = max(1, board_qty)
    shortages = compute_shortages(bom, board_qty=board_qty)
    order = OrderList(
        project_id=bom.project_id,
        bom_id=bom.id,
        board_qty=board_qty,
        name=name or f"{bom.name} ×{board_qty} order",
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
            required_qty=s.required,
            preferred_vendor="Digi-Key" if s.part.mpn else None,
        ))

    db.session.commit()
    return order


def export_digikey_csv(order: OrderList) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Quantity", "Customer Reference", "Part Number"])
    for line in order.lines:
        pn = line.vendor_pn or line.part.mpn or ""
        writer.writerow([line.quantity, order.name, pn])
    return buf.getvalue()
