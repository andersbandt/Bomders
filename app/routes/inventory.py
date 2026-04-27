from __future__ import annotations

import re
from pathlib import Path

from flask import (
    Blueprint, abort, current_app, flash, jsonify, redirect,
    render_template, request, url_for,
)
from sqlalchemy import func, or_, select
from werkzeug.utils import secure_filename

from app.classify import CATEGORIES
from app.db import db
from app.importers.digikey_csv import import_digikey_csv
from app.models import InventoryLedger, Part
from app.services.inventory import adjust, set_on_hand

bp = Blueprint("inventory", __name__, url_prefix="/inventory", template_folder="../templates")


def _save_upload(file_storage) -> Path:
    upload_dir = Path(current_app.config["UPLOAD_DIR"]) / "digikey"
    upload_dir.mkdir(parents=True, exist_ok=True)
    dest = upload_dir / secure_filename(file_storage.filename or "upload.csv")
    file_storage.save(dest)
    return dest


@bp.get("/")
def list_inventory():
    q = (request.args.get("q") or "").strip()
    cats = request.args.getlist("cat")  # multi-value: ?cat=Resistor&cat=Capacitor
    on_hand_col = func.coalesce(func.sum(InventoryLedger.delta), 0).label("on_hand")
    stmt = (
        select(Part, on_hand_col)
        .join(InventoryLedger, InventoryLedger.part_id == Part.id)
        .group_by(Part.id)
    )
    if q:
        needle = f"%{q.lower()}%"
        stmt = stmt.where(or_(
            func.lower(Part.mpn).like(needle),
            func.lower(Part.value).like(needle),
            func.lower(Part.description).like(needle),
            func.lower(Part.manufacturer).like(needle),
            func.lower(Part.category).like(needle),
        ))
    if cats:
        stmt = stmt.where(Part.category.in_(cats))
    stmt = stmt.order_by(Part.category.is_(None), Part.category, Part.mpn.is_(None), Part.mpn, Part.value)
    rows = db.session.execute(stmt).all()

    # Most recent paid unit_price per part (from order sync ledger entries)
    latest_ts_subq = (
        select(InventoryLedger.part_id,
               func.max(InventoryLedger.occurred_at).label("max_ts"))
        .where(InventoryLedger.unit_price.isnot(None))
        .group_by(InventoryLedger.part_id)
        .subquery()
    )
    paid_rows = db.session.execute(
        select(InventoryLedger.part_id, InventoryLedger.unit_price,
               InventoryLedger.occurred_at, InventoryLedger.note)
        .join(latest_ts_subq,
              (InventoryLedger.part_id == latest_ts_subq.c.part_id) &
              (InventoryLedger.occurred_at == latest_ts_subq.c.max_ts))
    ).all()

    _order_date_re = re.compile(r'\((\d{4}-\d{2}-\d{2})')

    def _order_date(note, fallback):
        m = _order_date_re.search(note or "")
        return m.group(1) if m else fallback.strftime('%Y-%m-%d')

    last_paid = {
        r.part_id: (r.unit_price, _order_date(r.note, r.occurred_at), r.note or "")
        for r in paid_rows
    }

    return render_template("inventory/list.html", rows=rows, q=q, cats=cats,
                           categories=CATEGORIES, last_paid=last_paid)


@bp.post("/import")
def upload_digikey():
    file = request.files.get("dk_file")
    mode_override = (request.form.get("mode") or "").strip() or None
    if not file or not file.filename:
        flash("No file uploaded.", "danger")
        return redirect(url_for("inventory.list_inventory"))
    saved = _save_upload(file)
    try:
        result = import_digikey_csv(saved, mode=mode_override)
    except Exception as e:
        db.session.rollback()
        flash(f"Digi-Key import failed: {e}", "danger")
        return redirect(url_for("inventory.list_inventory"))
    flash(
        f"Imported {saved.name} as {result.mode}: "
        f"{result.rows_applied} applied, {result.rows_skipped} skipped "
        f"({result.rows_read} total).",
        "success" if result.rows_applied or result.mode == "snapshot" else "warning",
    )
    return redirect(url_for("inventory.list_inventory"))


def _clear_ledger(part: Part) -> None:
    """Remove all ledger entries for a part. Part record and BOM associations are preserved."""
    for entry in list(part.ledger_entries):
        db.session.delete(entry)


@bp.post("/delete-bulk")
def delete_bulk():
    part_ids = [int(x) for x in request.form.getlist("part_ids") if x.isdigit()]
    if not part_ids:
        flash("No parts selected.", "warning")
        return redirect(url_for("inventory.list_inventory", q=request.form.get("q", ""), remove="1"))
    count = 0
    for part_id in part_ids:
        part = db.session.get(Part, part_id)
        if not part:
            continue
        _clear_ledger(part)
        count += 1
    db.session.commit()
    flash(f"Cleared stock for {count} parts.", "success")
    return redirect(url_for("inventory.list_inventory", q=request.form.get("q", "")))


@bp.post("/delete/<int:part_id>")
def delete_part(part_id: int):
    part = db.session.get(Part, part_id) or abort(404)
    label = part.mpn or part.value or f"part {part_id}"
    _clear_ledger(part)
    db.session.commit()
    flash(f"Cleared stock for {label}.", "success")
    q = request.form.get("q", "")
    return redirect(url_for("inventory.list_inventory",
                            q=q, remove="1" if request.form.get("remove") else ""))


@bp.post("/adjust/<int:part_id>")
def adjust_inventory(part_id: int):
    part = db.session.get(Part, part_id) or abort(404)
    raw = (request.form.get("target") or "").strip()
    if not raw:
        return redirect(url_for("inventory.list_inventory", q=request.form.get("q", "")))
    try:
        target = int(raw)
    except ValueError:
        flash("Target must be an integer.", "danger")
        return redirect(url_for("inventory.list_inventory"))
    note = (request.form.get("note") or "").strip() or None
    set_on_hand(part, target, note=note)
    flash(f"Set {part.mpn or part.value} on-hand to {target}.", "success")
    return redirect(url_for("inventory.list_inventory", q=request.form.get("q", "")))
