"""Supersets and drop sets: health_workout_entries.superset_next, health_sets.is_drop

Revision ID: e5c1a7b9d3f2
Revises: d2b8f4a6c1e9
Create Date: 2026-12-08 11:00:00.000000

Hand-written; verify with `alembic check`. Two columns with defaults, so existing entries stay
unlinked and existing sets stay ordinary sets.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'e5c1a7b9d3f2'
down_revision: Union[str, Sequence[str], None] = 'd2b8f4a6c1e9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('health_workout_entries', sa.Column('superset_next', sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column('health_sets', sa.Column('is_drop', sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade() -> None:
    op.drop_column('health_sets', 'is_drop')
    op.drop_column('health_workout_entries', 'superset_next')
