"""AGV journal upload: cursors, track points, AGV logs; events indexed by (agv_id, ts) for de-duplication

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-30
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "journal_cursors",
        sa.Column("agv_id", sa.Integer(), primary_key=True),
        sa.Column("journal_id", sa.String(64), nullable=False),
        sa.Column("last_seq", sa.Integer(), nullable=False),
        sa.Column("newest_seq", sa.Integer(), nullable=False),
        sa.Column("synced_at", sa.Float(), nullable=False),
        sa.Column("lost_records", sa.Integer(), nullable=False),
    )
    op.create_table(
        "track_points",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("agv_id", sa.Integer(), nullable=False),
        sa.Column("ts", sa.Float(), nullable=False),
        sa.Column("x", sa.Float(), nullable=False),
        sa.Column("y", sa.Float(), nullable=False),
        sa.Column("theta", sa.Float(), nullable=False),
        sa.Column("state", sa.String(24), nullable=False),
        sa.Column("speed_m_s", sa.Float(), nullable=False),
        sa.Column("battery_pct", sa.Float(), nullable=False),
        sa.Column("map_id", sa.String(32), nullable=False),
        sa.Column("mission_id", sa.String(64), nullable=False),
        sa.Column("step", sa.Integer(), nullable=False),
    )
    op.create_index("ix_track_points_agv_ts", "track_points", ["agv_id", "ts"])
    op.create_index("ix_track_points_ts", "track_points", ["ts"])
    op.create_table(
        "agv_logs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("agv_id", sa.Integer(), nullable=False),
        sa.Column("ts", sa.Float(), nullable=False),
        sa.Column("level", sa.String(16), nullable=False),
        sa.Column("source", sa.String(64), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
    )
    op.create_index("ix_agv_logs_agv_ts", "agv_logs", ["agv_id", "ts"])
    op.create_index("ix_agv_logs_ts", "agv_logs", ["ts"])
    op.create_index("ix_events_agv_ts", "events", ["agv_id", "ts"])


def downgrade() -> None:
    op.drop_index("ix_events_agv_ts", table_name="events")
    op.drop_table("agv_logs")
    op.drop_table("track_points")
    op.drop_table("journal_cursors")
