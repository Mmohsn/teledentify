from datetime import datetime, timezone
from ..extensions import db


class Appointment(db.Model):
    __tablename__ = "appointments"

    id         = db.Column(db.Integer, primary_key=True)
    patient_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    doctor_id  = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    slot_date  = db.Column(db.Date,    nullable=False)
    slot_time  = db.Column(db.String(5), nullable=False)   # "09:00"
    status     = db.Column(db.String(20), nullable=False, default="pending")
    # status values: pending | confirmed | visited | not_visited | cancelled
    notes      = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False,
                           default=lambda: datetime.now(timezone.utc))

    # Notification flags:
    #   doctor_notified=False  → doctor has a new unread pending booking
    #   patient_notified=False → patient has an unread status-change notification
    doctor_notified  = db.Column(db.Boolean, nullable=False, default=False)
    patient_notified = db.Column(db.Boolean, nullable=False, default=True)

    # Prevent double-booking the same slot at the database level
    __table_args__ = (
        db.UniqueConstraint("doctor_id", "slot_date", "slot_time",
                            name="uq_appointment_slot"),
        db.Index("ix_appointments_patient_id",  "patient_id"),
        db.Index("ix_appointments_doctor_id",   "doctor_id"),
        db.Index("ix_appointments_doctor_date", "doctor_id", "slot_date"),
        db.Index("ix_appointments_status",      "status"),
    )

    patient = db.relationship("User", foreign_keys=[patient_id],
                              backref=db.backref("appointments", lazy="dynamic"))
    doctor  = db.relationship("User", foreign_keys=[doctor_id],
                              backref=db.backref("doctor_appointments", lazy="dynamic"))

    def __repr__(self):
        return f"<Appointment patient={self.patient_id} doctor={self.doctor_id} {self.slot_date} {self.slot_time}>"
