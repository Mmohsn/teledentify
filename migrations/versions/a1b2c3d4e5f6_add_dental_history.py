"""add dental history

Revision ID: a1b2c3d4e5f6
Revises: f6a7b8c9d0e1
Create Date: 2026-03-14 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa

revision = 'a1b2c3d4e5f6'
down_revision = 'f6a7b8c9d0e1'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'dental_history',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('patient_id', sa.Integer(), nullable=False),
        sa.Column('previous_dental_visit', sa.String(length=10), nullable=True),
        sa.Column('visit_reason', sa.String(length=20), nullable=True),
        sa.Column('fillings_history', sa.Boolean(), nullable=True),
        sa.Column('extractions_history', sa.Boolean(), nullable=True),
        sa.Column('pulp_therapy', sa.Boolean(), nullable=True),
        sa.Column('steel_crowns', sa.Boolean(), nullable=True),
        sa.Column('recent_dental_pain', sa.Boolean(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('patient_id'),
    )


def downgrade():
    op.drop_table('dental_history')
