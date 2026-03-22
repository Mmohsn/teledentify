from datetime import datetime, timezone
from flask_login import UserMixin
from ..extensions import db, login_manager


@login_manager.user_loader
def load_user(user_id: str):
    """Load user by compound ID ``"<id>:<password_version>"``.
    The version segment ensures remember-me cookies are invalidated
    immediately when the password is changed on any device.
    """
    try:
        uid, version = user_id.split(":", 1)
        user = User.query.get(int(uid))
        if user is None or str(user.password_version) != version:
            return None
        return user
    except (ValueError, AttributeError):
        return None


class User(db.Model, UserMixin):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="patient")
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    approved_by = db.Column(db.Integer, nullable=True)
    approved_at = db.Column(db.DateTime, nullable=True)
    doctor_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    force_password_change = db.Column(db.Boolean, nullable=False, default=False)
    password_version = db.Column(db.Integer, nullable=False, default=0)

    # patient.doctor  → the doctor User assigned to this patient (many-to-one)
    # doctor.patients → dynamic query of all patients for this doctor (one-to-many)
    doctor = db.relationship(
        "User",
        foreign_keys="[User.doctor_id]",
        primaryjoin="User.doctor_id == User.id",
        remote_side="[User.id]",
        backref=db.backref("patients", lazy="dynamic"),
    )

    __table_args__ = (
        db.Index("ix_users_doctor_id", "doctor_id"),
        db.Index("ix_users_role",      "role"),
    )

    def get_id(self) -> str:
        """Return ``"<id>:<password_version>"`` so Flask-Login's remember-me
        cookie encodes the version; changing the password invalidates all
        existing cookies on every device.
        """
        return f"{self.id}:{self.password_version}"

    def __repr__(self):
        return f"<User {self.username} ({self.role})>"
