from __future__ import annotations

import csv
import io
from pathlib import Path

from flask import (
    Blueprint, Response, abort, current_app, flash, jsonify,
    redirect, render_template, request, url_for,
)
from werkzeug.utils import secure_filename

from app.db import db
from app.models import Cart, CartLine

bp = Blueprint("carts", __name__, url_prefix="/carts", template_folder="../templates")


def _save_upload(file_storage) -> Path:
    upload_dir = Path(current_app.config["UPLOAD_DIR"]) / "carts"
    upload_dir.mkdir(parents=True, exist_ok=True)
    dest = upload_dir / secure_filename(file_storage.filename or "cart.csv")
    file_storage.save(dest)
    return dest


# ── List ──────────────────────────────────────────────────────────────────────

@bp.get("/")
def list_carts():
    carts = db.session.query(Cart).order_by(Cart.imported_at.desc()).all()
    return render_template("carts/list.html", carts=carts)


@bp.post("/upload")
def upload_cart():
    file = request.files.get("cart_file")
    if not file or not file.filename:
        flash("No file uploaded.", "danger")
        return redirect(url_for("carts.list_carts"))
    name = (request.form.get("cart_name") or "").strip() or Path(file.filename).stem
    saved = _save_upload(file)
    try:
        from app.importers.cart_csv import import_cart_csv
        result = import_cart_csv(saved, name=name)
    except Exception as e:
        db.session.rollback()
        flash(f"Import failed: {e}", "danger")
        return redirect(url_for("carts.list_carts"))
    flash(f"Imported {result.rows_imported} lines into cart {name!r}.", "success")
    return redirect(url_for("carts.cart_detail", cart_id=result.cart.id))


# ── Detail ────────────────────────────────────────────────────────────────────

@bp.get("/<int:cart_id>")
def cart_detail(cart_id: int):
    cart = db.session.get(Cart, cart_id) or abort(404)
    lines = sorted(cart.lines, key=lambda l: (l.dk_pn or "", l.mpn or ""))
    total_cost = sum((l.extended_price or 0) for l in lines)
    n_backorder = sum(1 for l in lines if l.backorder_qty)
    n_low_stock = sum(
        1 for l in lines
        if l.stock_available is not None and l.stock_available < l.quantity and not l.backorder_qty
    )
    return render_template("carts/detail.html", cart=cart, lines=lines,
                           total_cost=round(total_cost, 2),
                           n_backorder=n_backorder, n_low_stock=n_low_stock)


@bp.patch("/<int:cart_id>")
def patch_cart(cart_id: int):
    cart = db.session.get(Cart, cart_id) or abort(404)
    payload = request.get_json(silent=True) or {}
    if "name" in payload:
        name = (payload["name"] or "").strip()
        if not name:
            return jsonify(error="name cannot be blank"), 400
        cart.name = name
    if "notes" in payload:
        cart.notes = (payload["notes"] or "").strip() or None
    db.session.commit()
    return jsonify(ok=True)


@bp.patch("/line/<int:line_id>")
def patch_cart_line(line_id: int):
    line = db.session.get(CartLine, line_id) or abort(404)
    payload = request.get_json(silent=True) or {}
    for field in ("dk_pn", "mpn", "manufacturer", "description", "customer_reference", "notes"):
        if field in payload:
            setattr(line, field, (payload[field] or "").strip() or None)
    if "quantity" in payload:
        try:
            line.quantity = max(1, int(payload["quantity"]))
        except (TypeError, ValueError):
            return jsonify(error="quantity must be a positive integer"), 400
        if line.unit_price:
            line.extended_price = round(line.unit_price * line.quantity, 4)
    db.session.commit()
    return jsonify(ok=True)


@bp.delete("/line/<int:line_id>")
def delete_cart_line(line_id: int):
    line = db.session.get(CartLine, line_id) or abort(404)
    db.session.delete(line)
    db.session.commit()
    return jsonify(ok=True)


# ── Refresh prices ─────────────────────────────────────────────────────────────

@bp.post("/<int:cart_id>/refresh")
def refresh_prices(cart_id: int):
    cart = db.session.get(Cart, cart_id) or abort(404)
    try:
        from app.integrations.digikey import get_dk_client
        client = get_dk_client()
    except Exception as e:
        flash(f"Digi-Key not configured: {e}", "danger")
        return redirect(url_for("carts.cart_detail", cart_id=cart_id))

    updated = skipped = 0
    for line in cart.lines:
        keyword = line.dk_pn or line.mpn
        if not keyword:
            skipped += 1
            continue
        try:
            results = client.search_products(keyword, limit=5)
        except Exception:
            skipped += 1
            continue

        product = None
        if line.dk_pn:
            dk_upper = line.dk_pn.upper()
            for p in results:
                if (p.get("DigiKeyProductNumber") or "").upper() == dk_upper:
                    product = p
                    break
        if product is None and results:
            product = results[0]

        if product is None:
            skipped += 1
            continue

        line.stock_available = product.get("QuantityAvailable")
        new_price = product.get("UnitPrice")
        if new_price is not None:
            line.unit_price = float(new_price)
            line.extended_price = round(line.unit_price * line.quantity, 4)
        # Fill in missing metadata
        if not line.mpn:
            line.mpn = product.get("ManufacturerProductNumber") or None
        if not line.manufacturer:
            mfr = product.get("Manufacturer") or {}
            line.manufacturer = (mfr.get("Name") or "").strip() or None
        if not line.description:
            desc = product.get("Description") or {}
            line.description = (desc.get("ProductDescription") or "").strip() or None
        updated += 1

    db.session.commit()
    flash(f"Refreshed {updated} lines from Digi-Key API ({skipped} skipped).", "success")
    return redirect(url_for("carts.cart_detail", cart_id=cart_id))


# ── Export ─────────────────────────────────────────────────────────────────────

def _safe_filename(name: str) -> str:
    return name.encode("ascii", "ignore").decode("ascii").replace(" ", "_").replace('"', "")


@bp.get("/<int:cart_id>/export-full.csv")
def export_full_csv(cart_id: int):
    """Full-fidelity CSV — re-importable into this app."""
    cart = db.session.get(Cart, cart_id) or abort(404)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Part Number", "Manufacturer Part Number", "Manufacturer",
                "Description", "Customer Reference", "Quantity",
                "Unit Price", "Extended Price", "Stock Available", "Backorder", "Notes"])
    for line in sorted(cart.lines, key=lambda l: (l.dk_pn or "", l.mpn or "")):
        w.writerow([
            line.dk_pn or "", line.mpn or "", line.manufacturer or "",
            line.description or "", line.customer_reference or "",
            line.quantity,
            f"{line.unit_price:.5f}" if line.unit_price else "",
            f"{line.extended_price:.4f}" if line.extended_price else "",
            line.stock_available if line.stock_available is not None else "",
            line.backorder_qty or "", line.notes or "",
        ])
    fname = f"{_safe_filename(cart.name)}_full.csv"
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{fname}"'})


@bp.get("/<int:cart_id>/export-dk.csv")
def export_dk_csv(cart_id: int):
    """Minimal DigiKey cart upload CSV."""
    cart = db.session.get(Cart, cart_id) or abort(404)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Part Number", "Quantity", "Customer Reference"])
    for line in sorted(cart.lines, key=lambda l: (l.dk_pn or "", l.mpn or "")):
        pn = line.dk_pn or line.mpn or ""
        if not pn:
            continue
        w.writerow([pn, line.quantity, line.customer_reference or ""])
    fname = f"{_safe_filename(cart.name)}_dk_upload.csv"
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{fname}"'})


# ── Delete ─────────────────────────────────────────────────────────────────────

@bp.post("/<int:cart_id>/delete")
def delete_cart(cart_id: int):
    cart = db.session.get(Cart, cart_id) or abort(404)
    name = cart.name
    db.session.delete(cart)
    db.session.commit()
    flash(f"Deleted cart {name!r}.", "success")
    return redirect(url_for("carts.list_carts"))
