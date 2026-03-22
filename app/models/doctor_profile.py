from datetime import datetime, timezone
from ..extensions import db


class DoctorProfile(db.Model):
    __tablename__ = "doctor_profiles"

    id         = db.Column(db.Integer, primary_key=True)
    doctor_id  = db.Column(db.Integer, db.ForeignKey("users.id"), unique=True, nullable=False)

    # Basic Information
    full_name         = db.Column(db.String(150),  nullable=True)
    profile_picture   = db.Column(db.String(300),  nullable=True)
    medical_title     = db.Column(db.String(100),  nullable=True)
    specialty         = db.Column(db.String(100),  nullable=True)
    gender            = db.Column(db.String(10),   nullable=True)
    languages         = db.Column(db.String(300),  nullable=True)

    # Professional Details
    years_of_experience = db.Column(db.Integer,    nullable=True)
    hospital_name       = db.Column(db.String(200), nullable=True)
    license_number      = db.Column(db.String(100), nullable=True)

    # Education & Qualifications
    degree              = db.Column(db.String(200), nullable=True)
    university          = db.Column(db.String(200), nullable=True)
    graduation_year     = db.Column(db.Integer,     nullable=True)
    additional_training = db.Column(db.Text,        nullable=True)

    # Availability & Booking
    available_days       = db.Column(db.String(200), nullable=True)
    time_slots           = db.Column(db.String(200), nullable=True)
    appointment_duration = db.Column(db.Integer,     nullable=True)
    consultation_fees    = db.Column(db.Float,       nullable=True)

    # Contact Information (restricted access)
    phone         = db.Column(db.String(30),  nullable=True)
    contact_email = db.Column(db.String(120), nullable=True)

    # Capacity
    max_patients = db.Column(db.Integer, default=50, nullable=False)

    # Ratings (auto-calculated)
    average_rating = db.Column(db.Float,   default=0.0)
    review_count   = db.Column(db.Integer, default=0)

    updated_at = db.Column(db.DateTime, nullable=True)

    doctor = db.relationship(
        "User",
        backref=db.backref("doctor_profile", uselist=False, cascade="all, delete-orphan", single_parent=True),
    )

    def __repr__(self):
        return f"<DoctorProfile doctor_id={self.doctor_id}>"


class DoctorRating(db.Model):
    __tablename__ = "doctor_ratings"

    id         = db.Column(db.Integer, primary_key=True)
    doctor_id  = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    patient_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    rating     = db.Column(db.Integer, nullable=False)   # 1–5
    review     = db.Column(db.Text,    nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        db.UniqueConstraint("doctor_id", "patient_id", name="uq_doctor_patient_rating"),
    )

    def __repr__(self):
        return f"<DoctorRating doctor={self.doctor_id} patient={self.patient_id} rating={self.rating}>"
