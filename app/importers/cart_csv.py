from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

from app.db import db
from app.models import Cart, CartLine

# Maps internal field names to possible CSV header spellings (lowercase, stripped)
_COL_ALIASES: dict[str, list[str]] = {
    "dk_pn":               ["part number", "digikey part number", "dk part number", "part_number"],
    "mpn":                 ["manufacturer part number", "mfr part number", "mfr. part number",
                            "manufacturer_part_number", "mpn"],
    "manufacturer":        ["manufacturer", "mfr"],
    "description":         ["description", "product description"],
    "customer_reference":  ["customer reference", "customer_reference", "reference", "cust ref"],
    "quantity":            ["quantity", "qty", "order qty"],
    "backorder_qty":       ["backorder", "backorder qty", "backorder quantity", "back order"],
    "unit_price":          ["unit price", "unit_price", "price"],
    "extended_price":      ["extended price", "extended_price", "total price", "ext price"],
}


def _map_headers(headers: list[str]) -> dict[str, int]:
    lower = [h.lower().strip() for h in headers]
    result: dict[str, int] = {}
    for field, aliases in _COL_ALIASES.items():
        for alias in aliases:
            if alias in lower:
                result[field] = lower.index(alias)
                break
    return result


def _price(s: str | None) -> float | None:
    if not s:
        return None
    try:
        return float(s.replace("$", "").replace(",", ""))
    except ValueError:
        return None


def _int(s: str | None, default: int = 0) -> int:
    try:
        return int(s or default)
    except ValueError:
        return default


@dataclass
class CartImportResult:
    cart: Cart
    rows_imported: int
    rows_skipped: int


def import_cart_csv(path: Path, name: str | None = None) -> CartImportResult:
    rows_imported = rows_skipped = 0

    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.reader(f)
        try:
            headers = next(reader)
        except StopIteration:
            raise ValueError("CSV file is empty")

        col = _map_headers(headers)

        cart = Cart(name=name or path.stem, source_filename=path.name)
        db.session.add(cart)
        db.session.flush()

        def get(row: list[str], field: str) -> str | None:
            idx = col.get(field)
            if idx is None or idx >= len(row):
                return None
            return row[idx].strip() or None

        for row in reader:
            if not any(c.strip() for c in row):
                continue
            dk_pn = get(row, "dk_pn")
            mpn = get(row, "mpn")
            if not dk_pn and not mpn:
                rows_skipped += 1
                continue

            qty = _int(get(row, "quantity"), default=1)
            backorder = _int(get(row, "backorder_qty"), default=0)
            unit_price = _price(get(row, "unit_price"))
            extended = _price(get(row, "extended_price"))
            if unit_price and not extended:
                extended = round(unit_price * qty, 4)

            db.session.add(CartLine(
                cart=cart,
                dk_pn=dk_pn,
                mpn=mpn,
                manufacturer=get(row, "manufacturer"),
                description=get(row, "description"),
                customer_reference=get(row, "customer_reference"),
                quantity=qty,
                unit_price=unit_price,
                extended_price=extended,
                backorder_qty=backorder or None,
            ))
            rows_imported += 1

    db.session.commit()
    return CartImportResult(cart=cart, rows_imported=rows_imported, rows_skipped=rows_skipped)
