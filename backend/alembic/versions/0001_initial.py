"""Initial schema: PostGIS, masjids, timings, users, fetched areas.

Revision ID: 0001
Revises:
"""
import sqlalchemy as sa
from alembic import op
from geoalchemy2 import Geography
from sqlalchemy.dialects.postgresql import JSONB

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

NOW = sa.text("now()")


def _ts(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), server_default=NOW, nullable=False)


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")

    op.create_table(
        "users",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("email", sa.String(255), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("role", sa.String(20), nullable=False, server_default="organiser"),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        _ts("created_at"),
        sa.CheckConstraint("role IN ('superadmin','organiser')", name="ck_users_role"),
    )

    op.create_table(
        "masjids",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("osm_id", sa.String(40), unique=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("location", Geography("POINT", srid=4326, spatial_index=False), nullable=False),
        sa.Column("address", sa.Text),
        sa.Column("city", sa.String(120)),
        sa.Column("phone", sa.String(60)),
        sa.Column("facilities", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("source", sa.String(10), nullable=False, server_default="osm"),
        sa.Column("photo_url", sa.Text),
        sa.Column("google_place_id", sa.String(255)),
        _ts("created_at"),
        _ts("updated_at"),
        sa.CheckConstraint("source IN ('osm','google','manual')", name="ck_masjids_source"),
    )
    op.create_index("ix_masjids_location", "masjids", ["location"], postgresql_using="gist")
    op.create_index("ix_masjids_name", "masjids", ["name"])

    op.create_table(
        "masjid_organisers",
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("masjid_id", sa.Integer, sa.ForeignKey("masjids.id", ondelete="CASCADE"), primary_key=True),
    )

    op.create_table(
        "azaan_jamaat_timings",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("masjid_id", sa.Integer, sa.ForeignKey("masjids.id", ondelete="CASCADE"), nullable=False),
        sa.Column("prayer", sa.String(10), nullable=False),
        sa.Column("azaan_time", sa.Time),
        sa.Column("jamaat_time", sa.Time),
        _ts("updated_at"),
        sa.Column("updated_by", sa.Integer, sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.UniqueConstraint("masjid_id", "prayer", name="uq_timing_masjid_prayer"),
        sa.CheckConstraint("prayer IN ('fajr','dhuhr','asr','maghrib','isha')", name="ck_timing_prayer"),
    )

    op.create_table(
        "jumuah_timings",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("masjid_id", sa.Integer, sa.ForeignKey("masjids.id", ondelete="CASCADE"), nullable=False),
        sa.Column("shift", sa.Integer, nullable=False, server_default="1"),
        sa.Column("khutbah_time", sa.Time),
        sa.Column("jamaat_time", sa.Time),
        sa.Column("notes", sa.Text),
        _ts("updated_at"),
        sa.Column("updated_by", sa.Integer, sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.UniqueConstraint("masjid_id", "shift", name="uq_jumuah_masjid_shift"),
    )

    op.create_table(
        "eid_timings",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("masjid_id", sa.Integer, sa.ForeignKey("masjids.id", ondelete="CASCADE"), nullable=False),
        sa.Column("eid_type", sa.String(10), nullable=False),
        sa.Column("year", sa.Integer, nullable=False),
        sa.Column("takbeer_time", sa.Time),
        sa.Column("jamaat_time", sa.Time),
        sa.Column("location_note", sa.Text),
        sa.Column("notes", sa.Text),
        _ts("updated_at"),
        sa.Column("updated_by", sa.Integer, sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.UniqueConstraint("masjid_id", "eid_type", "year", name="uq_eid_masjid_type_year"),
        sa.CheckConstraint("eid_type IN ('fitr','adha')", name="ck_eid_type"),
    )

    op.create_table(
        "fetched_areas",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("center", Geography("POINT", srid=4326, spatial_index=False), nullable=False),
        sa.Column("radius_m", sa.Integer, nullable=False),
        _ts("fetched_at"),
    )
    op.create_index("ix_fetched_areas_center", "fetched_areas", ["center"], postgresql_using="gist")


def downgrade() -> None:
    for table in (
        "fetched_areas",
        "eid_timings",
        "jumuah_timings",
        "azaan_jamaat_timings",
        "masjid_organisers",
        "masjids",
        "users",
    ):
        op.drop_table(table)
