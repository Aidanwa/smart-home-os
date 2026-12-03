"""users.session_version: login cookies can be revoked

Revision ID: c4e8a2f6d1b3
Revises: b7f3d1a9c2e5
Create Date: 2026-12-03 19:00:00.000000

Hand-written; verify with `alembic check`. One column with a server default of 0, which is what a
cookie made before this change counts as, so nobody is signed out by the migration.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c4e8a2f6d1b3'
down_revision: Union[str, Sequence[str], None] = 'b7f3d1a9c2e5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('users', sa.Column('session_version', sa.Integer(), server_default='0', nullable=False))


def downgrade() -> None:
    op.drop_column('users', 'session_version')
