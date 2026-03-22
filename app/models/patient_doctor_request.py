from datetime import datetime, timezone
from ..extensions import db


class PatientDoctorRequest(db.Model):
    __tablename__ = "patient_doctor_requests"

    id          = db.Column(db.Integer, primary_key=True)
    patient_id  = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    doctor_id   = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    status      = db.Column(db.String(20), nullable=False, default="pending")
    # status values: pending | approved | rejected
    requested_at     = db.Column(db.DateTime, nullable=False,
                                 default=lambda: datetime.now(timezone.utc))
    resolved_at      = db.Column(db.DateTime, nullable=True)
    patient_notified = db.Column(db.Boolean,  nullable=False, default=False)

    __table_args__ = (
        db.UniqueConstraint("patient_id", "doctor_id", name="uq_patient_doctor_request"),
        db.Index("ix_pdr_patient_id", "patient_id"),
        db.Index("ix_pdr_doctor_id",  "doctor_id"),
        db.Index("ix_pdr_status",     "status"),
    )

    patient = db.relationship("User", foreign_keys=[patient_id],
                              backref=db.backref("doctor_requests", lazy="dynamic"))
    doctor  = db.relationship("User", foreign_keys=[doctor_id],
                              backref=db.backref("patient_requests", lazy="dynamic"))
