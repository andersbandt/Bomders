from __future__ import annotations

from datetime import datetime, timezone
from dataclasses import dataclass, field

from sqlalchemy import and_

from app.db import db
from app.classify import classify
from app.models import InventoryLedger, Part
from app.integrations.digikey.client import DKClient
from app.importers.value_norm import fp_size, normalize_value


@dataclass
class EnrichResult:
    part_id: int
    mpn: str
    updated_fields: list[str] = field(default_factory=list)
    found: bool = False


@dataclass
class OrderSyncResult:
    orders_fetched: int
    lines_applied: int
    skipped_duplicate: int   # already in ledger (re-sync)
    skipped_zero_qty: int    # QuantityOrdered == 0 (cancelled/adjusted lines)
    skipped_no_id: int       # no MPN and no DK PN (service lines: shipping, fees, etc.)

    @property
    def lines_skipped(self) -> int:
        return self.skipped_duplicate + self.skipped_zero_qty + self.skipped_no_id


def _extract_cut_tape_pn(product: dict) -> str | None:
    """Return the cut-tape DK PN from ProductVariations, or None if not present."""
    for v in product.get("ProductVariations") or []:
        pkg = v.get("PackageType") or {}
        name = (pkg.get("Name") or "").lower()
        if "cut tape" in name:
            return v.get("DigiKeyProductNumber") or None
    return None


def _extract_value(product: dict) -> str | None:
    """Pull a normalized component value from DK Parameters (e.g. '10k', '100n')."""
    params = {
        (p.get("ParameterText") or ""): (p.get("ValueText") or "")
        for p in (product.get("Parameters") or [])
    }
    raw = (
        params.get("Resistance")
        or params.get("Capacitance")
        or params.get("Inductance")
        or None
    )
    return normalize_value(raw)


def _extract_package(product: dict) -> str | None:
    """Extract the 4-digit imperial size code from DK Parameters ('0402', '0603', etc.)."""
    params = {
        (p.get("ParameterText") or ""): (p.get("ValueText") or "")
        for p in (product.get("Parameters") or [])
    }
    raw = params.get("Package / Case") or params.get("Supplier Device Package") or None
    return fp_size(raw)


def _parse_product(product: dict) -> dict:
    """Normalize a DK product dict into flat fields we care about."""
    desc_block = product.get("Description") or {}
    manufacturer = product.get("Manufacturer") or {}
    unit_price = product.get("UnitPrice")

    desc_text = (
        desc_block.get("ProductDescription")
        or desc_block.get("DetailedDescription")
        or ""
    ).strip() or None

    mfr_name = (manufacturer.get("Name") or "").strip() or None

    return {
        "dk_pn": product.get("DigiKeyProductNumber") or product.get("DigiKeyPartNumber"),
        "dk_pn_ct": _extract_cut_tape_pn(product),
        "manufacturer": mfr_name,
        "description": desc_text,
        "datasheet_url": product.get("DatasheetUrl") or None,
        "stock_live": product.get("QuantityAvailable"),
        "price_live": float(unit_price) if unit_price is not None else None,
        "value": _extract_value(product),
        "footprint": _extract_package(product),
    }


def enrich_part(part: Part, client: DKClient) -> EnrichResult:
    result = EnrichResult(part_id=part.id, mpn=part.mpn or "")
    if not part.mpn:
        return result

    product = client.product_by_mpn(part.mpn)
    if not product:
        return result

    result.found = True
    parsed = _parse_product(product)

    for field_name, new_val in parsed.items():
        if new_val is None:
            continue
        if field_name in ("stock_live", "price_live", "dk_pn", "dk_pn_ct"):
            # Always overwrite live data fields
            if getattr(part, field_name) != new_val:
                setattr(part, field_name, new_val)
                result.updated_fields.append(field_name)
        else:
            # Only fill in blanks for descriptive fields
            if not getattr(part, field_name):
                setattr(part, field_name, new_val)
                result.updated_fields.append(field_name)

    part.dk_last_synced_at = datetime.now(timezone.utc)

    if not part.category:
        inferred = classify(
            description=part.description, value=part.value,
            footprint=part.footprint, mpn=part.mpn, manufacturer=part.manufacturer,
        )
        if inferred:
            part.category = inferred
            result.updated_fields.append("category")

    return result


def sync_orders(date_from: str, date_to: str, client: DKClient) -> OrderSyncResult:
    orders = client.list_orders(date_from, date_to)
    applied = 0
    skipped_duplicate = 0
    skipped_zero_qty = 0
    skipped_no_id = 0

    for order in orders:
        order_number = str(order.get("OrderNumber") or "")
        order_date = order.get("DateEntered", "")

        for sales_order in (order.get("SalesOrders") or []):
            so_id = str(sales_order.get("SalesOrderId") or "")

            for item in (sales_order.get("LineItems") or []):
                mpn = (item.get("ManufacturerProductNumber") or "").strip()
                dk_pn = (item.get("DigiKeyProductNumber") or "").strip()
                description = (item.get("Description") or "").strip()
                detail_id = str(item.get("DetailId") or "")
                qty = int(item.get("QuantityOrdered") or 0)
                raw_price = item.get("UnitPrice")
                unit_price = float(raw_price) if raw_price is not None else None

                if qty <= 0:
                    skipped_zero_qty += 1
                    continue

                # Fall back to DK PN when MPN is blank (some parts lack MPN in order data)
                identity_mpn = mpn or dk_pn
                if not identity_mpn:
                    skipped_no_id += 1
                    continue

                row_ref = f"{so_id}:{detail_id}" if detail_id else f"{so_id}:{identity_mpn}"
                existing = db.session.query(InventoryLedger).filter(
                    and_(InventoryLedger.source == "digikey_api_order",
                         InventoryLedger.source_ref == row_ref)
                ).one_or_none()
                if existing:
                    if existing.unit_price is None and unit_price is not None:
                        existing.unit_price = unit_price
                    skipped_duplicate += 1
                    continue

                key = Part.make_identity_key(identity_mpn, None, None)
                part = db.session.query(Part).filter(Part.identity_key == key).one_or_none()
                if part is None:
                    part = Part(
                        mpn=mpn or None,
                        dk_pn=dk_pn or None,
                        description=description or None,
                        identity_key=key,
                    )
                    db.session.add(part)
                    db.session.flush()
                else:
                    if dk_pn and not part.dk_pn:
                        part.dk_pn = dk_pn
                    if description and not part.description:
                        part.description = description

                db.session.add(InventoryLedger(
                    part=part,
                    delta=qty,
                    unit_price=unit_price,
                    source="digikey_api_order",
                    source_ref=row_ref,
                    note=f"DK order {order_number} / SO {so_id} ({order_date})",
                ))
                applied += 1

    db.session.commit()
    return OrderSyncResult(
        orders_fetched=len(orders),
        lines_applied=applied,
        skipped_duplicate=skipped_duplicate,
        skipped_zero_qty=skipped_zero_qty,
        skipped_no_id=skipped_no_id,
    )
