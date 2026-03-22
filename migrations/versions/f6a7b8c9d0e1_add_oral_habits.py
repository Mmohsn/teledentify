"""add oral_habits table

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
Create Date: 2026-03-14 08:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'f6a7b8c9d0e1'
down_revision = 'e5f6a7b8c9d0'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'oral_habits',
        sa.Column('id',                       sa.Integer(),   nullable=False),
        sa.Column('patient_id',               sa.Integer(),   nullable=False),
        # Feeding
        sa.Column('breastfeeding_duration',   sa.String(10),  nullable=True),
        sa.Column('bottle_feeding',           sa.Boolean(),   nullable=True),
        sa.Column('sleeping_with_bottle',     sa.Boolean(),   nullable=True),
        sa.Column('sweetened_milk',           sa.Boolean(),   nullable=True),
        sa.Column('night_feeding',            sa.Boolean(),   nullable=True),
        # Diet
        sa.Column('daily_sugar_frequency',    sa.String(10),  nullable=True),
        sa.Column('snacking_between_meals',   sa.Boolean(),   nullable=True),
        sa.Column('sugary_drinks',            sa.Boolean(),   nullable=True),
        # Oral hygiene
        sa.Column('brushing_start_age',       sa.String(10),  nullable=True),
        sa.Column('brushing_frequency',       sa.String(10),  nullable=True),
        sa.Column('who_brushes',              sa.String(10),  nullable=True),
        sa.Column('fluoride_toothpaste',      sa.Boolean(),   nullable=True),
        sa.Column('toothpaste_amount',        sa.String(10),  nullable=True),
        sa.Column('floss_use',                sa.Boolean(),   nullable=True),
        sa.Column('fluoride_varnish_history', sa.Boolean(),   nullable=True),
        sa.Column('updated_at',               sa.DateTime(),  nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('patient_id'),
    )


def downgrade():
    op.drop_table('oral_habits')
