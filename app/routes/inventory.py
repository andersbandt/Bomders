from __future__ import annotations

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
    on_hand_col = func.coalesce(func.sum(InventoryLedger.delta), 0).label("on_hand")
    stmt = (
        select(Part, on_hand_col)
        .outerjoin(InventoryLedger, InventoryLedger.part_id == Part.id)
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
    stmt = stmt.order_by(Part.category.is_(None), Part.category, Part.mpn.is_(None), Part.mpn, Part.value)
    rows = db.session.execute(stmt).all()
    return render_template("inventory/list.html", rows=rows, q=q, categories=CATEGORIES)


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


@bp.post("/adjust/<int:part_id>")
def adjust_inventory(part_id: int):
    part = db.session.get(Part, part_id) or abort(404)
    try:
        target = int(request.form.get("target", ""))
    except ValueError:
        flash("Target must be an integer.", "danger")
        return redirect(url_for("inventory.list_inventory"))
    note = (request.form.get("note") or "").strip() or None
    set_on_hand(part, target, note=note)
    flash(f"Set {part.mpn or part.value} on-hand to {target}.", "success")
    return redirect(url_for("inventory.list_inventory", q=request.form.get("q", "")))
