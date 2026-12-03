"""health profile: saved workouts

Revision ID: c9e4b2a7d1f8
Revises: a4d2e8c6f1b3
Create Date: 2026-12-02 22:30:00.000000

Hand-written; verify with `alembic check`. One nullable column (null = no saved workouts), so
existing rows are untouched.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = 'c9e4b2a7d1f8'
down_revision: Union[str, Sequence[str], None] = 'a4d2e8c6f1b3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('health_profiles', sa.Column('workout_templates', postgresql.JSONB(astext_type=sa.Text()), nullable=True))


def downgrade() -> None:
    op.drop_column('health_profiles', 'workout_templates')
