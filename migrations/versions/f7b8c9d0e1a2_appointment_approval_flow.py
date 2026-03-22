"""appointment approval flow

Adds doctor_notified and patient_notified columns to appointments,
and migrates legacy status values:
  booked    → confirmed  (already implicitly approved in the old flow)
  completed → visited    (already marked as visited in the old flow)

Revision ID: f7b8c9d0e1a2
Revises: eaab31132d1b
Create Date: 2026-03-22

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'f7b8c9d0e1a2'
down_revision = 'eaab31132d1b'
branch_labels = None
depends_on = None


def upgrade():
    # Add notification columns.
    # server_default='true' so existing rows are treated as already-read
    # (no spurious notification flood on first deploy).
    with op.batch_alter_table('appointments', schema=None) as batch_op:
        batch_op.add_column(
            sa.Column('doctor_notified', sa.Boolean(), nullable=False,
                      server_default=sa.text('true'))
        )
        batch_op.add_column(
            sa.Column('patient_notified', sa.Boolean(), nullable=False,
                      server_default=sa.text('true'))
        )

    # Migrate legacy status values to the new naming scheme
    op.execute("UPDATE appointments SET status = 'confirmed'  WHERE status = 'booked'")
    op.execute("UPDATE appointments SET status = 'visited'    WHERE status = 'completed'")


def downgrade():
    # Revert status values first, then drop columns
    op.execute("UPDATE appointments SET status = 'booked'     WHERE status = 'confirmed'")
    op.execute("UPDATE appointments SET status = 'completed'  WHERE status = 'visited'")

    with op.batch_alter_table('appointments', schema=None) as batch_op:
        batch_op.drop_column('patient_notified')
        batch_op.drop_column('doctor_notified')
