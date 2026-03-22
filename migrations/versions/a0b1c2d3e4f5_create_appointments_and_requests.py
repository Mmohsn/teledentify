"""create appointments and patient_doctor_requests tables

Revision ID: a0b1c2d3e4f5
Revises: 9d2f2fc1f6fa
Create Date: 2026-03-22 14:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'a0b1c2d3e4f5'
down_revision = '9d2f2fc1f6fa'
branch_labels = None
depends_on = None


def upgrade():
    # Create appointments table.
    # NOTE: unique constraint uq_appointment_slot is added by b6deceff41ad
    # NOTE: indexes are added by eaab31132d1b
    # NOTE: doctor_notified / patient_notified columns are added by f7b8c9d0e1a2
    op.create_table(
        'appointments',
        sa.Column('id',         sa.Integer(),     nullable=False),
        sa.Column('patient_id', sa.Integer(),     nullable=False),
        sa.Column('doctor_id',  sa.Integer(),     nullable=False),
        sa.Column('slot_date',  sa.Date(),        nullable=False),
        sa.Column('slot_time',  sa.String(5),     nullable=False),
        sa.Column('status',     sa.String(20),    nullable=False, server_default='pending'),
        sa.Column('notes',      sa.Text(),        nullable=True),
        sa.Column('created_at', sa.DateTime(),    nullable=False,
                  server_default=sa.text('now()')),
        sa.ForeignKeyConstraint(['patient_id'], ['users.id']),
        sa.ForeignKeyConstraint(['doctor_id'],  ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )

    # Create patient_doctor_requests table.
    # NOTE: indexes (ix_pdr_*) are added by eaab31132d1b
    op.create_table(
        'patient_doctor_requests',
        sa.Column('id',               sa.Integer(),  nullable=False),
        sa.Column('patient_id',       sa.Integer(),  nullable=False),
        sa.Column('doctor_id',        sa.Integer(),  nullable=False),
        sa.Column('status',           sa.String(20), nullable=False, server_default='pending'),
        sa.Column('requested_at',     sa.DateTime(), nullable=False,
                  server_default=sa.text('now()')),
        sa.Column('resolved_at',      sa.DateTime(), nullable=True),
        sa.Column('patient_notified', sa.Boolean(),  nullable=False, server_default=sa.text('false')),
        sa.ForeignKeyConstraint(['patient_id'], ['users.id']),
        sa.ForeignKeyConstraint(['doctor_id'],  ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('patient_id', 'doctor_id', name='uq_patient_doctor_request'),
    )


def downgrade():
    op.drop_table('patient_doctor_requests')
    op.drop_table('appointments')
