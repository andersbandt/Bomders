from __future__ import annotations

import csv
import io
from dataclasses import dataclass

from app.db import db
from app.models import BOM, BOMLine, OrderLine, OrderList, Part, on_hand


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


@dataclass
class DroppedLine:
    label: str          # refdes or fallback identifier
    value: str | None
    description: str | None
    quantity: int


@dataclass
class ExportResult:
    csv_text: str
    dropped: list[DroppedLine]


def _refdes_map(order: OrderList) -> dict[int, str]:
    if not order.bom_id:
        return {}
    return {
        bl.part_id: bl.refdes_list
        for bl in db.session.query(BOMLine).filter(BOMLine.bom_id == order.bom_id).all()
        if bl.refdes_list
    }


def export_dropped_lines(order: OrderList) -> list[DroppedLine]:
    """Rich info for lines that will be excluded from export (no part number)."""
    refdes_by_part = _refdes_map(order)
    dropped = []
    for line in sorted(order.lines, key=lambda l: (l.part.value or "", l.part.description or "")):
        if line.quantity <= 0:
            continue
        if not (line.vendor_pn or line.part.dk_pn_ct or line.part.dk_pn or line.part.preferred_dk_pn or line.part.mpn):
            ref = refdes_by_part.get(line.part_id)
            label = ref or line.part.value or f"part {line.part_id}"
            dropped.append(DroppedLine(
                label=label,
                value=line.part.value,
                description=line.part.description,
                quantity=line.quantity,
            ))
    return dropped


def export_dropped_csv(order: OrderList, dropped: list[DroppedLine]) -> str:
    """CSV of excluded lines in the same format as the main export, Part Number left blank."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Quantity", "Customer Reference", "DigiKey Part Number", "Manufacturer Part Number"])
    for d in dropped:
        writer.writerow([d.quantity, d.label, "", ""])
    return buf.getvalue()


def export_digikey_csv(order: OrderList) -> ExportResult:
    refdes_by_part = _refdes_map(order)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Quantity", "Customer Reference", "DigiKey Part Number", "Manufacturer Part Number"])
    dropped: list[str] = []

    for line in sorted(order.lines, key=lambda l: (l.part.mpn or "", l.part.value or "")):
        if line.quantity <= 0:
            continue
        pn = line.vendor_pn or line.part.dk_pn_ct or line.part.dk_pn or line.part.preferred_dk_pn or line.part.mpn or ""
        mpn = line.part.mpn or ""
        ref = refdes_by_part.get(line.part_id) or order.name
        if not pn:
            label = refdes_by_part.get(line.part_id) or line.part.value or f"part {line.part_id}"
            dropped.append(DroppedLine(
                label=label,
                value=line.part.value,
                description=line.part.description,
                quantity=line.quantity,
            ))
            continue
        writer.writerow([line.quantity, ref, pn, mpn])

    return ExportResult(csv_text=buf.getvalue(), dropped=dropped)
