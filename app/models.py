from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import ForeignKey, String, Text, Integer, DateTime, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import db


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Part(db.Model):
    __tablename__ = "parts"

    id: Mapped[int] = mapped_column(primary_key=True)
    mpn: Mapped[Optional[str]] = mapped_column(String(128), unique=True, index=True)
    manufacturer: Mapped[Optional[str]] = mapped_column(String(128))
    value: Mapped[Optional[str]] = mapped_column(String(128))
    footprint: Mapped[Optional[str]] = mapped_column(String(128))
    description: Mapped[Optional[str]] = mapped_column(Text)
    category: Mapped[Optional[str]] = mapped_column(String(32), index=True)
    datasheet_url: Mapped[Optional[str]] = mapped_column(Text)
    notes: Mapped[Optional[str]] = mapped_column(Text)
    dk_pn: Mapped[Optional[str]] = mapped_column(String(128), index=True)
    dk_pn_ct: Mapped[Optional[str]] = mapped_column(String(128))  # cut-tape variant
    preferred_dk_pn: Mapped[Optional[str]] = mapped_column(String(128))  # manual override for vf: parts
    stock_live: Mapped[Optional[int]] = mapped_column(Integer)
    price_live: Mapped[Optional[float]] = mapped_column()
    dk_last_synced_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    # identity_key = mpn (if present) else f"{value}|{footprint}"
    identity_key: Mapped[str] = mapped_column(String(256), unique=True, index=True)

    ledger_entries: Mapped[list["InventoryLedger"]] = relationship(back_populates="part", cascade="all, delete-orphan")
    bom_lines: Mapped[list["BOMLine"]] = relationship(back_populates="part")
    order_lines: Mapped[list["OrderLine"]] = relationship(back_populates="part")

    @staticmethod
    def make_identity_key(mpn: str | None, value: str | None, footprint: str | None) -> str:
        if mpn and mpn.strip():
            return f"mpn:{mpn.strip()}"
        v = (value or "").strip()
        fp = (footprint or "").strip()
        if not v and not fp:
            raise ValueError("Part needs at least one of mpn, value, or footprint to form an identity key")
        return f"vf:{v}|{fp}"


class Project(db.Model):
    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(256), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    notes: Mapped[Optional[str]] = mapped_column(Text)

    boms: Mapped[list["BOM"]] = relationship(back_populates="project", cascade="all, delete-orphan")


class BOM(db.Model):
    __tablename__ = "boms"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"))
    name: Mapped[str] = mapped_column(String(256))
    source_path: Mapped[Optional[str]] = mapped_column(Text)
    source_kind: Mapped[str] = mapped_column(String(32))  # "kicad_sch" | "csv"
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    version: Mapped[int] = mapped_column(Integer, default=1)

    project: Mapped[Project] = relationship(back_populates="boms")
    lines: Mapped[list["BOMLine"]] = relationship(back_populates="bom", cascade="all, delete-orphan")


class BOMLine(db.Model):
    __tablename__ = "bom_lines"

    id: Mapped[int] = mapped_column(primary_key=True)
    bom_id: Mapped[int] = mapped_column(ForeignKey("boms.id"))
    part_id: Mapped[int] = mapped_column(ForeignKey("parts.id"))
    refdes_list: Mapped[Optional[str]] = mapped_column(Text)  # "R1,R2,R5"
    quantity: Mapped[int] = mapped_column(Integer)
    per_line_notes: Mapped[Optional[str]] = mapped_column(Text)

    bom: Mapped[BOM] = relationship(back_populates="lines")
    part: Mapped[Part] = relationship(back_populates="bom_lines")


class InventoryLedger(db.Model):
    __tablename__ = "inventory_ledger"
    __table_args__ = (
        UniqueConstraint("source", "source_ref", name="uq_ledger_source_ref"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    part_id: Mapped[int] = mapped_column(ForeignKey("parts.id"))
    delta: Mapped[int] = mapped_column(Integer)  # signed
    unit_price: Mapped[Optional[float]] = mapped_column()  # price paid per unit at time of this entry
    source: Mapped[str] = mapped_column(String(64))  # "digikey_snapshot" | "digikey_order" | "manual"
    source_ref: Mapped[Optional[str]] = mapped_column(String(256))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    note: Mapped[Optional[str]] = mapped_column(Text)

    part: Mapped[Part] = relationship(back_populates="ledger_entries")


class OrderList(db.Model):
    __tablename__ = "order_lists"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[Optional[int]] = mapped_column(ForeignKey("projects.id"))
    bom_id: Mapped[Optional[int]] = mapped_column(ForeignKey("boms.id"))
    board_qty: Mapped[int] = mapped_column(Integer, default=1)
    name: Mapped[str] = mapped_column(String(256))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    status: Mapped[str] = mapped_column(String(16), default="draft")  # "draft" | "placed"

    lines: Mapped[list["OrderLine"]] = relationship(back_populates="order", cascade="all, delete-orphan")


class OrderLine(db.Model):
    __tablename__ = "order_lines"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("order_lists.id"))
    part_id: Mapped[int] = mapped_column(ForeignKey("parts.id"))
    quantity: Mapped[int] = mapped_column(Integer)
    required_qty: Mapped[Optional[int]] = mapped_column(Integer)
    preferred_vendor: Mapped[Optional[str]] = mapped_column(String(64))
    vendor_pn: Mapped[Optional[str]] = mapped_column(String(128))
    notes: Mapped[Optional[str]] = mapped_column(Text)

    order: Mapped[OrderList] = relationship(back_populates="lines")
    part: Mapped[Part] = relationship(back_populates="order_lines")


class Cart(db.Model):
    __tablename__ = "carts"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(256))
    source_filename: Mapped[Optional[str]] = mapped_column(String(256))
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    notes: Mapped[Optional[str]] = mapped_column(Text)

    lines: Mapped[list["CartLine"]] = relationship(back_populates="cart", cascade="all, delete-orphan")


class CartLine(db.Model):
    __tablename__ = "cart_lines"

    id: Mapped[int] = mapped_column(primary_key=True)
    cart_id: Mapped[int] = mapped_column(ForeignKey("carts.id"))
    dk_pn: Mapped[Optional[str]] = mapped_column(String(128))
    mpn: Mapped[Optional[str]] = mapped_column(String(128))
    manufacturer: Mapped[Optional[str]] = mapped_column(String(128))
    description: Mapped[Optional[str]] = mapped_column(Text)
    customer_reference: Mapped[Optional[str]] = mapped_column(String(256))
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    unit_price: Mapped[Optional[float]] = mapped_column()
    extended_price: Mapped[Optional[float]] = mapped_column()
    stock_available: Mapped[Optional[int]] = mapped_column(Integer)
    backorder_qty: Mapped[Optional[int]] = mapped_column(Integer)
    notes: Mapped[Optional[str]] = mapped_column(Text)
    pricing_tiers_json: Mapped[Optional[str]] = mapped_column(Text)  # JSON: [{break_qty, unit_price}, ...]

    cart: Mapped["Cart"] = relationship(back_populates="lines")


def on_hand(part_id: int) -> int:
    """Sum of all ledger deltas for a part. Zero if no ledger history."""
    result = db.session.query(func.coalesce(func.sum(InventoryLedger.delta), 0)).filter(
        InventoryLedger.part_id == part_id
    ).scalar()
    return int(result or 0)
