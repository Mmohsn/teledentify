from datetime import datetime, timezone
from .. import db


class DentalHistory(db.Model):
    __tablename__ = "dental_history"

    id         = db.Column(db.Integer, primary_key=True)
    patient_id = db.Column(db.Integer, db.ForeignKey("users.id"), unique=True, nullable=False)

    # Visit info
    previous_dental_visit = db.Column(db.String(10), nullable=True)
    visit_reason          = db.Column(db.String(20), nullable=True)

    # Treatment history (Boolean, nullable)
    fillings_history    = db.Column(db.Boolean, nullable=True)
    extractions_history = db.Column(db.Boolean, nullable=True)
    pulp_therapy        = db.Column(db.Boolean, nullable=True)
    steel_crowns        = db.Column(db.Boolean, nullable=True)
    recent_dental_pain  = db.Column(db.Boolean, nullable=True)

    updated_at = db.Column(db.DateTime, nullable=True)

    patient = db.relationship("User", backref=db.backref("dental_history", uselist=False))
