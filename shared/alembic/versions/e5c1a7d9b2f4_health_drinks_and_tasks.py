"""health profile: drinks list, daily tasks

Revision ID: e5c1a7d9b2f4
Revises: b8d4f1e6a3c7
Create Date: 2026-12-02 18:00:00.000000

Hand-written; verify with `alembic check`. Adds three nullable columns (null = the defaults in
health/drinks.py and health/tasks.py), so existing rows are untouched.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = 'e5c1a7d9b2f4'
down_revision: Union[str, Sequence[str], None] = 'b8d4f1e6a3c7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('health_profiles', sa.Column('drinks', postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column('health_profiles', sa.Column('daily_tasks', postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column('health_profiles', sa.Column('tasks_from', sa.Date(), nullable=True))


def downgrade() -> None:
    op.drop_column('health_profiles', 'tasks_from')
    op.drop_column('health_profiles', 'daily_tasks')
    op.drop_column('health_profiles', 'drinks')
