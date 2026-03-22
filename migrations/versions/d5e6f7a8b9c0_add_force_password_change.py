"""add force_password_change to users

Revision ID: d5e6f7a8b9c0
Revises: c3d4e5f6a7b8
Create Date: 2026-03-18 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa

revision = 'd5e6f7a8b9c0'
down_revision = 'c3d4e5f6a7b8'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        'users',
        sa.Column('force_password_change', sa.Boolean(), nullable=False,
                  server_default=sa.false())
    )


def downgrade():
    op.drop_column('users', 'force_password_change')
