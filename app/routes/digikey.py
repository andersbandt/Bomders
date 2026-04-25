from __future__ import annotations

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

from app.db import db
from app.models import Part

bp = Blueprint("digikey", __name__, url_prefix="/digikey", template_folder="../templates")


def _client():
    from app.integrations.digikey import get_dk_client
    return get_dk_client()


@bp.get("/")
def status():
    try:
        from app.integrations.digikey import get_dk_auth
        auth = get_dk_auth()
        configured = auth.configured
        sandbox = auth.sandbox
        config_error = None
    except RuntimeError as e:
        configured = False
        sandbox = True
        config_error = str(e)
    return render_template("digikey/status.html",
                           configured=configured, sandbox=sandbox, config_error=config_error)


@bp.post("/sync-orders")
def sync_orders():
    date_from = (request.form.get("date_from") or "").strip()
    date_to = (request.form.get("date_to") or "").strip()
    if not date_from or not date_to:
        flash("Both start and end dates are required.", "danger")
        return redirect(url_for("digikey.status"))
    try:
        from app.integrations.digikey.sync import sync_orders as _sync
        result = _sync(date_from, date_to, _client())
    except Exception as e:
        db.session.rollback()
        flash(f"Order sync failed: {e}", "danger")
        return redirect(url_for("digikey.status"))
    parts = [f"{result.lines_applied} added"]
    if result.skipped_duplicate:
        parts.append(f"{result.skipped_duplicate} already imported")
    if result.skipped_zero_qty:
        parts.append(f"{result.skipped_zero_qty} zero-qty (cancelled/adjusted)")
    if result.skipped_no_id:
        parts.append(f"{result.skipped_no_id} no identifier (shipping/fees)")
    flash(
        f"Synced {result.orders_fetched} orders: {', '.join(parts)}.",
        "success" if result.lines_applied else "info",
    )
    return redirect(url_for("digikey.status"))


@bp.post("/enrich/<int:part_id>")
def enrich_part(part_id: int):
    part = db.session.get(Part, part_id) or abort(404)
    try:
        from app.integrations.digikey.sync import enrich_part as _enrich
        result = _enrich(part, _client())
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        flash(f"Enrich failed for {part.mpn}: {e}", "danger")
        return redirect(url_for("inventory.list_inventory"))
    if not result.found:
        flash(f"No DK match found for {part.mpn}.", "warning")
    else:
        flash(f"Updated {part.mpn}: {', '.join(result.updated_fields) or 'nothing new'}.", "success")
    return redirect(url_for("inventory.list_inventory"))


@bp.post("/enrich-all")
def enrich_all():
    parts = db.session.query(Part).filter(Part.mpn.isnot(None)).all()
    try:
        client = _client()
        from app.integrations.digikey.sync import enrich_part as _enrich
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
        flash(f"Bulk enrich failed: {e}", "danger")
        return redirect(url_for("digikey.status"))
    flash(f"Enriched {len(parts)} parts: {found} matched DK, {updated} had new data.", "success")
    return redirect(url_for("inventory.list_inventory"))
