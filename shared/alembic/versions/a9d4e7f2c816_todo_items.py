"""todo_items: each person's to-do list (docs/todos.md)

Revision ID: a9d4e7f2c816
Revises: c4e8a2f6d1b3
Create Date: 2026-12-07 12:00:00.000000

Hand-written; verify with `alembic check`. A new table only, so nothing existing changes.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = 'a9d4e7f2c816'
down_revision: Union[str, Sequence[str], None] = 'c4e8a2f6d1b3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'todo_items',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('user_id', sa.UUID(), nullable=False),
        sa.Column('title', sa.String(length=200), nullable=False),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('importance', sa.String(length=1), server_default='B', nullable=False),
        sa.Column('effort', sa.String(length=6), server_default='medium', nullable=False),
        sa.Column('due_date', sa.Date(), nullable=True),
        sa.Column('status', sa.String(length=8), server_default='open', nullable=False),
        sa.Column('frog_day', sa.Date(), nullable=True),
        sa.Column('source', sa.String(length=10), server_default='app', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('done_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_todo_items_user_status', 'todo_items', ['user_id', 'status'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_todo_items_user_status', table_name='todo_items')
    op.drop_table('todo_items')
