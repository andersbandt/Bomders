from __future__ import annotations

from pathlib import Path

from flask import (
    Blueprint, abort, current_app, flash, jsonify, redirect,
    render_template, request, url_for,
)
from werkzeug.utils import secure_filename

from app.classify import CATEGORIES
from app.db import db
from app.importers.csv_bom import import_csv_bom
from app.importers.kicad_sch import KicadCliError, import_kicad_sch
from app.models import BOM, BOMLine, Part, Project, on_hand

bp = Blueprint("projects", __name__, url_prefix="/projects", template_folder="../templates")


def _save_upload(file_storage, subdir: str) -> Path:
    upload_dir = Path(current_app.config["UPLOAD_DIR"]) / subdir
    upload_dir.mkdir(parents=True, exist_ok=True)
    safe_name = secure_filename(file_storage.filename or "upload")
    dest = upload_dir / safe_name
    file_storage.save(dest)
    return dest


@bp.get("/")
def list_projects():
    projects = db.session.query(Project).order_by(Project.created_at.desc()).all()
    return render_template("projects/list.html", projects=projects)


@bp.post("/")
def create_project():
    name = (request.form.get("name") or "").strip()
    notes = (request.form.get("notes") or "").strip() or None
    if not name:
        flash("Project name is required.", "danger")
        return redirect(url_for("projects.list_projects"))
    if db.session.query(Project).filter_by(name=name).first():
        flash(f"A project named {name!r} already exists.", "warning")
        return redirect(url_for("projects.list_projects"))
    project = Project(name=name, notes=notes)
    db.session.add(project)
    db.session.commit()
    flash(f"Created project {name!r}.", "success")
    return redirect(url_for("projects.project_detail", project_id=project.id))


@bp.get("/<int:project_id>")
def project_detail(project_id: int):
    project = db.session.get(Project, project_id) or abort(404)
    boms = sorted(project.boms, key=lambda b: (b.name, -b.version))
    return render_template("projects/detail.html", project=project, boms=boms)


@bp.post("/<int:project_id>/delete")
def delete_project(project_id: int):
    project = db.session.get(Project, project_id) or abort(404)
    name = project.name
    # Delete associated orders first (not cascade-linked in the model)
    from app.models import OrderList
    db.session.query(OrderList).filter(OrderList.project_id == project_id).delete()
    db.session.delete(project)
    db.session.commit()
    flash(f"Deleted project {name!r} and all its BOMs and orders.", "success")
    return redirect(url_for("projects.list_projects"))


@bp.post("/<int:project_id>/upload")
def upload_bom(project_id: int):
    project = db.session.get(Project, project_id) or abort(404)
    file = request.files.get("bom_file")
    if not file or not file.filename:
        flash("No file uploaded.", "danger")
        return redirect(url_for("projects.project_detail", project_id=project_id))

    bom_name = (request.form.get("bom_name") or "").strip() or Path(file.filename).stem
    saved = _save_upload(file, f"project_{project_id}")

    try:
        if saved.suffix.lower() == ".kicad_sch":
            bom = import_kicad_sch(saved, project=project, name=bom_name)
        else:
            bom = import_csv_bom(saved, project=project, name=bom_name, source_kind="csv")
    except KicadCliError as e:
        flash(f"kicad-cli error: {e}", "danger")
        return redirect(url_for("projects.project_detail", project_id=project_id))
    except Exception as e:
        db.session.rollback()
        flash(f"Import failed: {e}", "danger")
        return redirect(url_for("projects.project_detail", project_id=project_id))

    flash(f"Imported {len(bom.lines)} BOM lines as {bom.name} v{bom.version}.", "success")
    return redirect(url_for("projects.bom_detail", project_id=project_id, bom_id=bom.id))


@bp.post("/<int:project_id>/bom/<int:bom_id>/delete")
def delete_bom(project_id: int, bom_id: int):
    bom = db.session.get(BOM, bom_id) or abort(404)
    if bom.project_id != project_id:
        abort(404)
    label = f"{bom.name} v{bom.version}"
    db.session.delete(bom)
    db.session.commit()
    flash(f"Deleted BOM {label}.", "success")
    return redirect(url_for("projects.project_detail", project_id=project_id))


@bp.get("/<int:project_id>/bom/<int:bom_id>")
def bom_detail(project_id: int, bom_id: int):
    bom = db.session.get(BOM, bom_id) or abort(404)
    if bom.project_id != project_id:
        abort(404)

    rows = []
    for line in sorted(bom.lines, key=lambda l: (l.part.value or "", l.part.footprint or "")):
        stock = on_hand(line.part_id)
        rows.append({
            "line": line,
            "part": line.part,
            "on_hand": stock,
            "shortage": max(0, line.quantity - stock),
        })
    return render_template("projects/bom_detail.html", bom=bom, rows=rows, categories=CATEGORIES)


@bp.patch("/bom_line/<int:line_id>")
def patch_bom_line(line_id: int):
    line = db.session.get(BOMLine, line_id) or abort(404)
    payload = request.get_json(silent=True) or {}
    if "quantity" in payload:
        try:
            line.quantity = max(0, int(payload["quantity"]))
        except (TypeError, ValueError):
            return jsonify(error="quantity must be an integer"), 400
    if "per_line_notes" in payload:
        line.per_line_notes = (payload["per_line_notes"] or "").strip() or None
    db.session.commit()
    return jsonify(ok=True, quantity=line.quantity, per_line_notes=line.per_line_notes)


@bp.delete("/bom_line/<int:line_id>")
def delete_bom_line(line_id: int):
    line = db.session.get(BOMLine, line_id) or abort(404)
    db.session.delete(line)
    db.session.commit()
    return jsonify(ok=True)


# Fields editable on a Part via the inline-edit UI. MPN is handled specially because
# it's part of the identity key — editing it may require rekeying.
_PART_TEXT_FIELDS = ("manufacturer", "value", "footprint", "description", "category", "datasheet_url", "notes", "preferred_dk_pn")


@bp.patch("/part/<int:part_id>")
def patch_part(part_id: int):
    part = db.session.get(Part, part_id) or abort(404)
    payload = request.get_json(silent=True) or {}
    changed = []
    for field in _PART_TEXT_FIELDS:
        if field in payload:
            setattr(part, field, (payload[field] or "").strip() or None)
            changed.append(field)
    if "mpn" in payload:
        new_mpn = (payload["mpn"] or "").strip() or None
        if new_mpn != part.mpn:
            part.mpn = new_mpn
            # Re-derive identity_key since MPN drives it.
            part.identity_key = Part.make_identity_key(part.mpn, part.value, part.footprint)
        changed.append("mpn")
    try:
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        return jsonify(error=f"update failed: {e}"), 400
    return jsonify(ok=True, changed=changed)
