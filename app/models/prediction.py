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

    # Caries detection images (nullable — only set for caries predictions)
    original_image = db.Column(db.String(255), nullable=True)
    result_image_1 = db.Column(db.String(255), nullable=True)  # Model 1 annotated
    result_image_2 = db.Column(db.String(255), nullable=True)  # Model 2 annotated
    result_image_3 = db.Column(db.String(255), nullable=True)  # Model 3 annotated
    user = db.relationship("User", backref=db.backref("predictions", lazy=True))

    __table_args__ = (
        db.Index("ix_predictions_user_id",      "user_id"),
        db.Index("ix_predictions_doctor_id",    "doctor_id"),
        db.Index("ix_predictions_service_type", "service_type"),
    )

    def __repr__(self):
        return f"<Prediction {self.service_type} → {self.result_label}>"
