from __future__ import annotations

import datetime as dt

from geoalchemy2 import Geography
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    Time,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

PRAYERS = ("fajr", "dhuhr", "asr", "maghrib", "isha")


class User(Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint("role IN ('superadmin','organiser')", name="ck_users_role"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20), default="organiser")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Masjid(Base):
    __tablename__ = "masjids"
    __table_args__ = (CheckConstraint("source IN ('osm','google','manual')", name="ck_masjids_source"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    # OSM element reference such as "node/123" or "way/456" (ids are only unique per element type).
    osm_id: Mapped[str | None] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(255))
    location = mapped_column(Geography("POINT", srid=4326, spatial_index=False), nullable=False)
    address: Mapped[str | None] = mapped_column(Text)
    city: Mapped[str | None] = mapped_column(String(120))
    phone: Mapped[str | None] = mapped_column(String(60))
    facilities: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    source: Mapped[str] = mapped_column(String(10), default="osm")
    photo_url: Mapped[str | None] = mapped_column(Text)
    google_place_id: Mapped[str | None] = mapped_column(String(255))
    google_photo_ref: Mapped[str | None] = mapped_column(Text)
    google_photo_credit: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class MasjidOrganiser(Base):
    __tablename__ = "masjid_organisers"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    masjid_id: Mapped[int] = mapped_column(ForeignKey("masjids.id", ondelete="CASCADE"), primary_key=True)


class AzaanJamaatTiming(Base):
    __tablename__ = "azaan_jamaat_timings"
    __table_args__ = (
        UniqueConstraint("masjid_id", "prayer", name="uq_timing_masjid_prayer"),
        CheckConstraint("prayer IN ('fajr','dhuhr','asr','maghrib','isha')", name="ck_timing_prayer"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    masjid_id: Mapped[int] = mapped_column(ForeignKey("masjids.id", ondelete="CASCADE"))
    prayer: Mapped[str] = mapped_column(String(10))
    azaan_time: Mapped[dt.time | None] = mapped_column(Time)
    jamaat_time: Mapped[dt.time | None] = mapped_column(Time)
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class JumuahTiming(Base):
    __tablename__ = "jumuah_timings"
    __table_args__ = (UniqueConstraint("masjid_id", "shift", name="uq_jumuah_masjid_shift"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    masjid_id: Mapped[int] = mapped_column(ForeignKey("masjids.id", ondelete="CASCADE"))
    shift: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    khutbah_time: Mapped[dt.time | None] = mapped_column(Time)
    jamaat_time: Mapped[dt.time | None] = mapped_column(Time)
    notes: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class EidTiming(Base):
    __tablename__ = "eid_timings"
    __table_args__ = (
        UniqueConstraint("masjid_id", "eid_type", "year", name="uq_eid_masjid_type_year"),
        CheckConstraint("eid_type IN ('fitr','adha')", name="ck_eid_type"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    masjid_id: Mapped[int] = mapped_column(ForeignKey("masjids.id", ondelete="CASCADE"))
    eid_type: Mapped[str] = mapped_column(String(10))
    year: Mapped[int] = mapped_column(Integer)
    takbeer_time: Mapped[dt.time | None] = mapped_column(Time)
    jamaat_time: Mapped[dt.time | None] = mapped_column(Time)
    location_note: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class FetchedArea(Base):
    __tablename__ = "fetched_areas"

    id: Mapped[int] = mapped_column(primary_key=True)
    center = mapped_column(Geography("POINT", srid=4326, spatial_index=False), nullable=False)
    radius_m: Mapped[int] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(10), default="osm", server_default="osm")
    fetched_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
