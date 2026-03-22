"""doctor_id fk and relationship

Revision ID: c1c9526b4911
Revises: 17386f91d5d5
Create Date: 2026-03-13 19:50:51.669717

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'c1c9526b4911'
down_revision = '17386f91d5d5'
branch_labels = None
depends_on = None


def upgrade():
    # SQLite does not enforce FK constraints; the relationship is handled at the ORM level.
    pass


def downgrade():
    pass
