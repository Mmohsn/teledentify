from datetime import datetime, timezone
from ..extensions import db


class PatientProfile(db.Model):
    __tablename__ = "patient_profiles"

    id         = db.Column(db.Integer, primary_key=True)
    patient_id = db.Column(db.Integer, db.ForeignKey("users.id"), unique=True, nullable=False)

    age                = db.Column(db.Integer,     nullable=True)
    sex                = db.Column(db.String(10),  nullable=True)
    nationality        = db.Column(db.String(80),  nullable=True)
    birth_order        = db.Column(db.Integer,     nullable=True)
    number_of_siblings = db.Column(db.Integer,     nullable=True)
    parent_education   = db.Column(db.String(30),  nullable=True)
    household_income   = db.Column(db.String(20),  nullable=True)
    residence_type     = db.Column(db.String(20),  nullable=True)
    updated_at         = db.Column(db.DateTime,    nullable=True)

    patient = db.relationship("User", backref=db.backref("profile", uselist=False))

    def __repr__(self):
        return f"<PatientProfile patient_id={self.patient_id}>"
