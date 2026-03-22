import os
import sys

from app.extensions import db, bcrypt
from app.models.user import User

password = os.environ.get("ADMIN_PASSWORD")
if not password:
    print("ERROR: Set the ADMIN_PASSWORD environment variable before running this script.")
    print("  Example:  ADMIN_PASSWORD='MyStr0ng#Pass' flask shell < create_admin.py")
    sys.exit(1)

email = os.environ.get("ADMIN_EMAIL", "admin@teledentify.com")
username = os.environ.get("ADMIN_USERNAME", "Admin")

if User.query.filter_by(email=email).first():
    print(f"Admin with email {email!r} already exists — skipping.")
    sys.exit(0)

admin = User(
    username=username,
    email=email,
    password_hash=bcrypt.generate_password_hash(password).decode("utf-8"),
    role="admin_doctor",
    is_active=True,
)
db.session.add(admin)
db.session.commit()
print(f"Admin created: {admin.username} <{admin.email}>")
