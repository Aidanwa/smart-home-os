"""calendar: per-person switch, and calendar-only API tokens

Revision ID: b7f3d1a9c2e5
Revises: d2f7a9c4e1b8
Create Date: 2026-12-03 17:00:00.000000

Hand-written; verify with `alembic check`. A new table, and one nullable column (null = a full
API token, as every existing one is), so existing rows are untouched.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b7f3d1a9c2e5'
down_revision: Union[str, Sequence[str], None] = 'd2f7a9c4e1b8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('calendar_profiles',
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('enabled', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('user_id')
    )
    op.add_column('api_tokens', sa.Column('scope', sa.String(length=16), nullable=True))


def downgrade() -> None:
    op.drop_column('api_tokens', 'scope')
    op.drop_table('calendar_profiles')
