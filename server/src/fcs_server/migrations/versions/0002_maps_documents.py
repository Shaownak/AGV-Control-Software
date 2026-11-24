"""maps, versioned route graphs / missions, publications

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-24
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "map_versions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("map_id", sa.String(32), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("resolution_m", sa.Float(), nullable=False),
        sa.Column("origin_x", sa.Float(), nullable=False),
        sa.Column("origin_y", sa.Float(), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("occupied_thresh", sa.Float(), nullable=False),
        sa.Column("free_thresh", sa.Float(), nullable=False),
        sa.Column("image_png", sa.LargeBinary(), nullable=False),
        sa.Column("checksum", sa.String(64), nullable=False),
        sa.Column("source_agv", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("created_by", sa.String(64), nullable=False),
        sa.UniqueConstraint("map_id", "version", name="uq_map_versions_map_id_version"),
    )
    op.create_index("ix_map_versions_map_id", "map_versions", ["map_id"])

    op.create_table(
        "doc_versions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("doc_id", sa.String(32), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("ref_id", sa.String(32), nullable=False),
        sa.Column("doc", sa.JSON(), nullable=False),
        sa.Column("checksum", sa.String(64), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("created_by", sa.String(64), nullable=False),
        sa.UniqueConstraint("kind", "doc_id", "version", name="uq_doc_versions_kind_doc_id_version"),
    )
    op.create_index("ix_doc_versions_kind", "doc_versions", ["kind"])
    op.create_index("ix_doc_versions_doc_id", "doc_versions", ["doc_id"])

    op.create_table(
        "publications",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("ts", sa.Float(), nullable=False),
        sa.Column("user", sa.String(64), nullable=False),
        sa.Column("agv_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("doc_id", sa.String(32), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("ok", sa.Boolean(), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
    )
    op.create_index("ix_publications_ts", "publications", ["ts"])
    op.create_index("ix_publications_agv_id", "publications", ["agv_id"])


def downgrade() -> None:
    for table in ("publications", "doc_versions", "map_versions"):
        op.drop_table(table)
