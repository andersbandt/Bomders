from __future__ import annotations

from flask import (
    Blueprint, Response, abort, flash, jsonify, redirect,
    render_template, request, url_for,
)

from app.db import db
from app.models import BOM, OrderLine, OrderList
from app.services.orders import export_digikey_csv, export_dropped_csv, export_dropped_lines, generate_order_list

bp = Blueprint("orders", __name__, url_prefix="/orders", template_folder="../templates")


@bp.get("/")
def list_orders():
    orders = db.session.query(OrderList).order_by(OrderList.created_at.desc()).all()
    return render_template("orders/list.html", orders=orders)


@bp.post("/generate/bom/<int:bom_id>")
def generate_from_bom(bom_id: int):
    bom = db.session.get(BOM, bom_id) or abort(404)
    try:
        board_qty = max(1, int(request.form.get("board_qty") or 1))
    except ValueError:
        board_qty = 1
    order = generate_order_list(bom, board_qty=board_qty)
    if not order.lines:
        flash(f"No shortages — inventory covers {board_qty}× this BOM.", "info")
        return redirect(url_for("projects.bom_detail", project_id=bom.project_id, bom_id=bom.id))
    flash(f"Generated order for {board_qty} board(s) with {len(order.lines)} lines.", "success")
    return redirect(url_for("orders.order_detail", order_id=order.id))


@bp.get("/<int:order_id>")
def order_detail(order_id: int):
    from app.services.matching import compute_coverage
    order = db.session.get(OrderList, order_id) or abort(404)
    lines = sorted(order.lines, key=lambda l: (l.part.mpn or "", l.part.value or ""))
    coverage = compute_coverage(lines)
    total_req = sum(c.required for c in coverage)
    total_have = sum(min(c.on_hand, c.required) for c in coverage)
    overall_pct = min(100, round(total_have / total_req * 100)) if total_req else 100
    export_dropped = export_dropped_lines(order)
    from app.services.orders import _refdes_map
    refdes_by_part = _refdes_map(order)
    line_costs = {line.id: round((line.part.price_live or 0) * line.quantity, 2) for line in lines}
    total_cost = round(sum(line_costs.values()), 2)
    return render_template("orders/detail.html", order=order, lines=lines,
                           coverage=coverage, overall_pct=overall_pct,
                           export_dropped=export_dropped,
                           refdes_by_part=refdes_by_part,
                           line_costs=line_costs, total_cost=total_cost)


@bp.patch("/<int:order_id>")
def patch_order(order_id: int):
    order = db.session.get(OrderList, order_id) or abort(404)
    payload = request.get_json(silent=True) or {}
    if "name" in payload:
        name = (payload["name"] or "").strip()
        if not name:
            return jsonify(error="name cannot be blank"), 400
        order.name = name
    db.session.commit()
    return jsonify(ok=True)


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


@bp.post("/<int:order_id>/set-board-qty")
def set_board_qty(order_id: int):
    order = db.session.get(OrderList, order_id) or abort(404)
    try:
        new_qty = max(1, int(request.form.get("board_qty") or 1))
    except ValueError:
        flash("Board quantity must be a positive integer.", "danger")
        return redirect(url_for("orders.order_detail", order_id=order_id))

    order.board_qty = new_qty

    # Recalculate required_qty and shortage quantity for every line.
    if order.bom_id:
        from app.models import BOMLine, on_hand as _on_hand
        bom_qtys: dict[int, int] = {
            bl.part_id: bl.quantity
            for bl in db.session.query(BOMLine).filter(BOMLine.bom_id == order.bom_id).all()
        }
        for line in list(order.lines):
            bom_qty = bom_qtys.get(line.part_id, line.required_qty or line.quantity)
            required = bom_qty * new_qty
            need = max(0, required - _on_hand(line.part_id))
            if need == 0:
                db.session.delete(line)
            else:
                line.required_qty = required
                line.quantity = need

    db.session.commit()
    return redirect(url_for("orders.order_detail", order_id=order_id))


@bp.post("/<int:order_id>/delete")
def delete_order(order_id: int):
    order = db.session.get(OrderList, order_id) or abort(404)
    name = order.name
    db.session.delete(order)
    db.session.commit()
    flash(f"Deleted order {name!r}.", "success")
    return redirect(url_for("orders.list_orders"))


@bp.post("/<int:order_id>/enrich")
def enrich_order(order_id: int):
    order = db.session.get(OrderList, order_id) or abort(404)
    parts = [line.part for line in order.lines if line.part.mpn]
    if not parts:
        flash("No parts with MPNs to enrich.", "warning")
        return redirect(url_for("orders.order_detail", order_id=order_id))
    try:
        from app.integrations.digikey import get_dk_client
        from app.integrations.digikey.sync import enrich_part as _enrich
        client = get_dk_client()
        found = updated = 0
        for part in parts:
            result = _enrich(part, client)
            if result.found:
                found += 1
            if result.updated_fields:
                updated += 1
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        flash(f"Enrich failed: {e}", "danger")
        return redirect(url_for("orders.order_detail", order_id=order_id))
    flash(f"Enriched {len(parts)} parts: {found} matched on DK, {updated} updated.", "success")
    return redirect(url_for("orders.order_detail", order_id=order_id))


@bp.post("/<int:order_id>/place")
def mark_placed(order_id: int):
    order = db.session.get(OrderList, order_id) or abort(404)
    order.status = "placed"
    db.session.commit()
    flash(f"Marked order {order.name!r} as placed. Import the Digi-Key CSV when it arrives to update inventory.", "success")
    return redirect(url_for("orders.order_detail", order_id=order.id))


def _ascii_filename(name: str) -> str:
    """Make a filename safe for a quoted Content-Disposition filename parameter."""
    ascii_name = name.encode("ascii", "ignore").decode("ascii")
    # Strip chars that would break a quoted-string value
    return ascii_name.replace("\\", "").replace('"', "").replace(" ", "_")


@bp.get("/<int:order_id>/export-excluded.csv")
def export_excluded_csv(order_id: int):
    order = db.session.get(OrderList, order_id) or abort(404)
    dropped = export_dropped_lines(order)
    fname = f"{_ascii_filename(order.name)}_excluded.csv"
    return Response(export_dropped_csv(order, dropped), mimetype="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{fname}"'})


@bp.get("/<int:order_id>/export.csv")
def export_csv(order_id: int):
    order = db.session.get(OrderList, order_id) or abort(404)
    result = export_digikey_csv(order)
    fname = f"{_ascii_filename(order.name)}.csv"
    return Response(result.csv_text, mimetype="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{fname}"'})
