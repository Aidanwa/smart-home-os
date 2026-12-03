"""routines: preset (made from a ready-made reminder)

Revision ID: d2f7a9c4e1b8
Revises: c9e4b2a7d1f8
Create Date: 2026-12-03 12:00:00.000000

Hand-written; verify with `alembic check`. One nullable column (null = an ordinary routine) and a
unique (owner, preset) constraint; nulls never clash, so existing rows are untouched.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd2f7a9c4e1b8'
down_revision: Union[str, Sequence[str], None] = 'c9e4b2a7d1f8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('routines', sa.Column('preset', sa.String(length=40), nullable=True))
    op.create_unique_constraint('uq_routines_owner_preset', 'routines', ['owner_user_id', 'preset'])


def downgrade() -> None:
    op.drop_constraint('uq_routines_owner_preset', 'routines', type_='unique')
    op.drop_column('routines', 'preset')
