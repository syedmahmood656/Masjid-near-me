"""Forget which areas were fetched from OpenStreetMap.

Earlier versions recorded an area as "fetched" even when Overpass had answered with an empty result plus an error
remark (overloaded/timeout), which hid the masjids of that area for 30 days. Clearing the cache only means the
next search in each area asks OpenStreetMap again; no masjid data is touched.

Revision ID: 0002
Revises: 0001
"""
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DELETE FROM fetched_areas")


def downgrade() -> None:
    pass
