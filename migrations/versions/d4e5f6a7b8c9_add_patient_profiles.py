"""add patient_profiles table

Revision ID: d4e5f6a7b8c9
Revises: c1c9526b4911
Create Date: 2026-03-13 20:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'd4e5f6a7b8c9'
down_revision = 'c1c9526b4911'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'patient_profiles',
        sa.Column('id',                 sa.Integer(),    nullable=False),
        sa.Column('patient_id',         sa.Integer(),    nullable=False),
        sa.Column('age',                sa.Integer(),    nullable=True),
        sa.Column('sex',                sa.String(10),   nullable=True),
        sa.Column('nationality',        sa.String(80),   nullable=True),
        sa.Column('birth_order',        sa.Integer(),    nullable=True),
        sa.Column('number_of_siblings', sa.Integer(),    nullable=True),
        sa.Column('parent_education',   sa.String(30),   nullable=True),
        sa.Column('household_income',   sa.String(20),   nullable=True),
        sa.Column('residence_type',     sa.String(20),   nullable=True),
        sa.Column('updated_at',         sa.DateTime(),   nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('patient_id'),
    )


def downgrade():
    op.drop_table('patient_profiles')
