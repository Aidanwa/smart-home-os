"""home residents

Revision ID: a4d2e8c6f1b3
Revises: e5c1a7d9b2f4
Create Date: 2026-12-02 20:00:00.000000

Hand-written; verify with `alembic check`. A new table only, so existing rows are untouched.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a4d2e8c6f1b3'
down_revision: Union[str, Sequence[str], None] = 'e5c1a7d9b2f4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('home_residents',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('home_id', sa.UUID(), nullable=False),
    sa.Column('name', sa.String(length=50), server_default='', nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=True),
    sa.Column('position', sa.Integer(), server_default='0', nullable=False),
    sa.ForeignKeyConstraint(['home_id'], ['home_profile.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('user_id')
    )
    op.create_index(op.f('ix_home_residents_home_id'), 'home_residents', ['home_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_home_residents_home_id'), table_name='home_residents')
    op.drop_table('home_residents')
