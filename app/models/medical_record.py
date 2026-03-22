from datetime import datetime, timezone
from .. import db


class MedicalRecord(db.Model):
    __tablename__ = "medical_records"

    id         = db.Column(db.Integer, primary_key=True)
    patient_id = db.Column(db.Integer, nullable=False)
    doctor_id  = db.Column(db.Integer, nullable=False)
    visit_date = db.Column(db.Date, nullable=False)
    diagnosis  = db.Column(db.Text, nullable=True)
    treatment  = db.Column(db.Text, nullable=True)
    notes      = db.Column(db.Text, nullable=True)
    attachment = db.Column(db.String(255), nullable=True)   # stored filename only
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        db.Index("ix_medical_records_patient_id", "patient_id"),
        db.Index("ix_medical_records_doctor_id",  "doctor_id"),
    )

    def __repr__(self):
        return f"<MedicalRecord patient={self.patient_id} date={self.visit_date}>"
