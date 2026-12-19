"""Google Places enrichment: photo reference/credit, per-source fetched areas, unique place ids.

Revision ID: 0003
Revises: 0002
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("masjids", sa.Column("google_photo_ref", sa.Text, nullable=True))
    op.add_column("masjids", sa.Column("google_photo_credit", JSONB, nullable=True))
    op.create_index(
        "uq_masjids_google_place_id",
        "masjids",
        ["google_place_id"],
        unique=True,
        postgresql_where=sa.text("google_place_id IS NOT NULL"),
    )
    # Overpass and Google are queried (and expire) independently, so each fetched area records which one it was.
    op.add_column("fetched_areas", sa.Column("source", sa.String(10), nullable=False, server_default="osm"))
    op.create_check_constraint("ck_fetched_areas_source", "fetched_areas", "source IN ('osm','google')")


def downgrade() -> None:
    op.drop_constraint("ck_fetched_areas_source", "fetched_areas")
    op.drop_column("fetched_areas", "source")
    op.drop_index("uq_masjids_google_place_id", table_name="masjids")
    op.drop_column("masjids", "google_photo_credit")
    op.drop_column("masjids", "google_photo_ref")

