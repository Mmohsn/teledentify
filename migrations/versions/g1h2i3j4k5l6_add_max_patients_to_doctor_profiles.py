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
    with op.batch_alter_table('doctor_profiles', schema=None) as batch_op:
        batch_op.add_column(
            sa.Column('max_patients', sa.Integer(), nullable=False, server_default='50')
        )


def downgrade():
    with op.batch_alter_table('doctor_profiles', schema=None) as batch_op:
        batch_op.drop_column('max_patients')
