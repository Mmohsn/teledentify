"""add medical_history table

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-03-13 20:30:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'e5f6a7b8c9d0'
down_revision = 'd4e5f6a7b8c9'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'medical_history',
        sa.Column('id',                          sa.Integer(),    nullable=False),
        sa.Column('patient_id',                  sa.Integer(),    nullable=False),
        sa.Column('premature_birth',              sa.Boolean(),    nullable=True),
        sa.Column('systemic_disease',             sa.String(200),  nullable=True),
        sa.Column('medications_affecting_saliva', sa.Boolean(),    nullable=True),
        sa.Column('special_healthcare_needs',     sa.Boolean(),    nullable=True),
        sa.Column('mouth_breathing',              sa.Boolean(),    nullable=True),
        sa.Column('updated_at',                   sa.DateTime(),   nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('patient_id'),
    )


def downgrade():
    op.drop_table('medical_history')
