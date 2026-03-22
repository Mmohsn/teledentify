from ..models.user import User
from ..extensions import db
from ..auth.utils import hash_password, check_password


def register_user(username, email, password, role="patient", doctor_id=None):
    password_hash = hash_password(password)
    assigned_role = "doctor_pending" if role == "doctor" else "patient"
    assigned_doctor_id = doctor_id if assigned_role == "patient" else None
    user = User(
        username=username,
        email=email,
        password_hash=password_hash,
        role=assigned_role,
        doctor_id=assigned_doctor_id,
    )
    db.session.add(user)
    db.session.commit()
    return user


def get_user_by_email(email):
    return User.query.filter_by(email=email).first()


def verify_password(user, password):
    return check_password(user.password_hash, password)
