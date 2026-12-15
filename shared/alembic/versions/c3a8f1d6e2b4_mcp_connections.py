"""Claude connections: oauth_clients and mcp_connections

Revision ID: c3a8f1d6e2b4
Revises: b7d4e2a9c3f1
Create Date: 2026-12-11 10:00:00.000000

Hand-written; verify with `alembic check`. Two new tables, nothing existing changes
(services/gateway/connector/, docs/claude-connector.md).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = 'c3a8f1d6e2b4'
down_revision: Union[str, Sequence[str], None] = 'b7d4e2a9c3f1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('oauth_clients',
    sa.Column('id', sa.String(length=64), nullable=False),
    sa.Column('name', sa.String(length=80), nullable=False),
    sa.Column('redirect_uris', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('secret_hash', sa.String(length=64), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('mcp_connections',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=False),
    sa.Column('client_id', sa.String(length=64), nullable=False),
    sa.Column('name', sa.String(length=80), nullable=False),
    sa.Column('areas', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('session_version', sa.Integer(), nullable=False),
    sa.Column('access_hash', sa.String(length=64), nullable=False),
    sa.Column('access_expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('refresh_hash', sa.String(length=64), nullable=False),
    sa.Column('prev_refresh_hash', sa.String(length=64), nullable=True),
    sa.Column('refresh_expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('last_used_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['client_id'], ['oauth_clients.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('access_hash'),
    sa.UniqueConstraint('refresh_hash')
    )
    op.create_index(op.f('ix_mcp_connections_user_id'), 'mcp_connections', ['user_id'], unique=False)
    op.create_index(op.f('ix_mcp_connections_client_id'), 'mcp_connections', ['client_id'], unique=False)
    op.create_index(op.f('ix_mcp_connections_prev_refresh_hash'), 'mcp_connections', ['prev_refresh_hash'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_mcp_connections_prev_refresh_hash'), table_name='mcp_connections')
    op.drop_index(op.f('ix_mcp_connections_client_id'), table_name='mcp_connections')
    op.drop_index(op.f('ix_mcp_connections_user_id'), table_name='mcp_connections')
    op.drop_table('mcp_connections')
    op.drop_table('oauth_clients')
