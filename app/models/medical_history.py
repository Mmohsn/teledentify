from datetime import datetime, timezone
from ..extensions import db


class MedicalHistory(db.Model):
    __tablename__ = "medical_history"

    id         = db.Column(db.Integer, primary_key=True)
    patient_id = db.Column(db.Integer, db.ForeignKey("users.id"), unique=True, nullable=False)

    premature_birth               = db.Column(db.Boolean, nullable=True)
    systemic_disease              = db.Column(db.String(200), nullable=True)
    medications_affecting_saliva  = db.Column(db.Boolean, nullable=True)
    special_healthcare_needs      = db.Column(db.Boolean, nullable=True)
    mouth_breathing               = db.Column(db.Boolean, nullable=True)
    updated_at                    = db.Column(db.DateTime, nullable=True)

    patient = db.relationship("User", backref=db.backref("medical_history", uselist=False))

    def __repr__(self):
        return f"<MedicalHistory patient_id={self.patient_id}>"
