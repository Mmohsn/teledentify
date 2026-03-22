"""add medical records

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-03-14 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa

revision = 'c3d4e5f6a7b8'
down_revision = 'b2c3d4e5f6a7'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'medical_records',
        sa.Column('id',         sa.Integer(),     nullable=False),
        sa.Column('patient_id', sa.Integer(),     nullable=False),
        sa.Column('doctor_id',  sa.Integer(),     nullable=False),
        sa.Column('visit_date', sa.Date(),         nullable=False),
        sa.Column('diagnosis',  sa.Text(),         nullable=True),
        sa.Column('treatment',  sa.Text(),         nullable=True),
        sa.Column('notes',      sa.Text(),         nullable=True),
        sa.Column('attachment', sa.String(255),    nullable=True),
        sa.Column('created_at', sa.DateTime(),     nullable=True),
        sa.PrimaryKeyConstraint('id'),
    )


def downgrade():
    op.drop_table('medical_records')
