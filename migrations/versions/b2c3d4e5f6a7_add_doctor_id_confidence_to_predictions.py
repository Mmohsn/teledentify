"""add doctor_id and confidence to predictions

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-03-14 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa

revision = 'b2c3d4e5f6a7'
down_revision = 'a1b2c3d4e5f6'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('predictions', sa.Column('doctor_id', sa.Integer(), nullable=True))
    op.add_column('predictions', sa.Column('confidence', sa.Float(), nullable=True))


def downgrade():
    op.drop_column('predictions', 'confidence')
    op.drop_column('predictions', 'doctor_id')
