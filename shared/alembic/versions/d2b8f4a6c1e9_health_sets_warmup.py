"""health_sets.warmup: mark a set as a warm-up (kept out of stats, records and muscle counts)

Revision ID: d2b8f4a6c1e9
Revises: a9d4e7f2c816
Create Date: 2026-12-07 14:00:00.000000

Hand-written; verify with `alembic check`. One column with a default, so existing sets become
working sets and nothing else changes.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd2b8f4a6c1e9'
down_revision: Union[str, Sequence[str], None] = 'a9d4e7f2c816'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('health_sets', sa.Column('warmup', sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade() -> None:
    op.drop_column('health_sets', 'warmup')
