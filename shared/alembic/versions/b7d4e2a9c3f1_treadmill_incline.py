"""Treadmill incline: health_workout_entries.incline_pct

Revision ID: b7d4e2a9c3f1
Revises: e5c1a7b9d3f2
Create Date: 2026-12-09 10:00:00.000000

Hand-written; verify with `alembic check`. One nullable column: existing entries have no incline
(a treadmill run with none is treated as 1%, like running outside).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b7d4e2a9c3f1'
down_revision: Union[str, Sequence[str], None] = 'e5c1a7b9d3f2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('health_workout_entries', sa.Column('incline_pct', sa.Double(), nullable=True))


def downgrade() -> None:
    op.drop_column('health_workout_entries', 'incline_pct')
