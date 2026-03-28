"""add max_patients to doctor_profiles

Revision ID: g1h2i3j4k5l6
Revises: f7b8c9d0e1a2
Create Date: 2026-03-22 17:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'g1h2i3j4k5l6'
down_revision = 'f7b8c9d0e1a2'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE doctor_profiles ADD COLUMN IF NOT EXISTS max_patients INTEGER NOT NULL DEFAULT 50")


def downgrade():
    op.execute("ALTER TABLE doctor_profiles DROP COLUMN IF EXISTS max_patients")
