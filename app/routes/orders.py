from __future__ import annotations

from flask import (
    Blueprint, Response, abort, flash, jsonify, redirect,
    render_template, request, url_for,
)

from app.db import db
from app.models import BOM, OrderLine, OrderList
from app.services.orders import export_digikey_csv, generate_order_list

bp = Blueprint("orders", __name__, url_prefix="/orders", template_folder="../templates")


@bp.get("/")
def list_orders():
    orders = db.session.query(OrderList).order_by(OrderList.created_at.desc()).all()
    return render_template("orders/list.html", orders=orders)


@bp.post("/generate/bom/<int:bom_id>")
def generate_from_bom(bom_id: int):
    bom = db.session.get(BOM, bom_id) or abort(404)
    order = generate_order_list(bom)
    if not order.lines:
        flash("No shortages — inventory covers this BOM.", "info")
        return redirect(url_for("projects.bom_detail", project_id=bom.project_id, bom_id=bom.id))
    flash(f"Generated order with {len(order.lines)} lines.", "success")
    return redirect(url_for("orders.order_detail", order_id=order.id))


@bp.get("/<int:order_id>")
def order_detail(order_id: int):
    order = db.session.get(OrderList, order_id) or abort(404)
    lines = sorted(order.lines, key=lambda l: (l.part.mpn or "", l.part.value or ""))
    return render_template("orders/detail.html", order=order, lines=lines)


@bp.patch("/line/<int:line_id>")
def patch_order_line(line_id: int):
    line = db.session.get(OrderLine, line_id) or abort(404)
    payload = request.get_json(silent=True) or {}
    if "quantity" in payload:
        try:
            line.quantity = max(0, int(payload["quantity"]))
        except (TypeError, ValueError):
            return jsonify(error="quantity must be an integer"), 400
    if "preferred_vendor" in payload:
        line.preferred_vendor = (payload["preferred_vendor"] or "").strip() or None
    if "vendor_pn" in payload:
        line.vendor_pn = (payload["vendor_pn"] or "").strip() or None
    if "notes" in payload:
        line.notes = (payload["notes"] or "").strip() or None
    db.session.commit()
    return jsonify(ok=True, quantity=line.quantity)


@bp.delete("/line/<int:line_id>")
def delete_order_line(line_id: int):
    line = db.session.get(OrderLine, line_id) or abort(404)
    db.session.delete(line)
    db.session.commit()
    return jsonify(ok=True)


@bp.post("/<int:order_id>/place")
def mark_placed(order_id: int):
    order = db.session.get(OrderList, order_id) or abort(404)
    order.status = "placed"
    db.session.commit()
    flash(f"Marked order {order.name!r} as placed. Import the Digi-Key CSV when it arrives to update inventory.", "success")
    return redirect(url_for("orders.order_detail", order_id=order.id))


@bp.get("/<int:order_id>/export.csv")
def export_csv(order_id: int):
    order = db.session.get(OrderList, order_id) or abort(404)
    csv_text = export_digikey_csv(order)
    fname = f"{order.name.replace(' ', '_')}.csv"
    return Response(csv_text, mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={fname}"})
