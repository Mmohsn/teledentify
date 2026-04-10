from datetime import datetime, timezone
from ..extensions import db


class Prediction(db.Model):
    __tablename__ = "predictions"

    id = db.Column(db.Integer, primary_key=True)
    user_id      = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    doctor_id    = db.Column(db.Integer, nullable=True)
    service_type = db.Column(db.String(50),  nullable=False)   # "anxiety" | "behavior" | "caries"
    result_label = db.Column(db.String(100), nullable=False)
    confidence   = db.Column(db.Float,       nullable=True)
    created_at   = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    # Caries detection images — one set per angle (angle_1..angle_5)
    # original_image / result_image_1 = angle 1 (front)
    # original_image_N / result_image_N = angle N (right, left, upper, lower)
    original_image   = db.Column(db.String(255), nullable=True)  # angle 1 original
    result_image_1   = db.Column(db.String(255), nullable=True)  # angle 1 result
    original_image_2 = db.Column(db.String(255), nullable=True)  # angle 2 original
    result_image_2   = db.Column(db.String(255), nullable=True)  # angle 2 result
    original_image_3 = db.Column(db.String(255), nullable=True)  # angle 3 original
    result_image_3   = db.Column(db.String(255), nullable=True)  # angle 3 result
    original_image_4 = db.Column(db.String(255), nullable=True)  # angle 4 original
    result_image_4   = db.Column(db.String(255), nullable=True)  # angle 4 result
    original_image_5 = db.Column(db.String(255), nullable=True)  # angle 5 original
    result_image_5   = db.Column(db.String(255), nullable=True)  # angle 5 result
    user = db.relationship("User", backref=db.backref("predictions", lazy=True))

    __table_args__ = (
        db.Index("ix_predictions_user_id",      "user_id"),
        db.Index("ix_predictions_doctor_id",    "doctor_id"),
        db.Index("ix_predictions_service_type", "service_type"),
    )

    def __repr__(self):
        return f"<Prediction {self.service_type} → {self.result_label}>"
