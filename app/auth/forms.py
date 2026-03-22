import re

from flask_wtf import FlaskForm
from flask_babel import lazy_gettext as _l
from wtforms import StringField, PasswordField, SubmitField, BooleanField, RadioField
from wtforms.validators import DataRequired, Email, Length, EqualTo, ValidationError, Optional


def _strong_password(form, field):
    """Require at least one uppercase letter, one digit, and one special character."""
    pw = field.data or ""
    if not re.search(r"[A-Z]", pw):
        raise ValidationError(_l("Password must contain at least one uppercase letter."))
    if not re.search(r"\d", pw):
        raise ValidationError(_l("Password must contain at least one number."))
    if not re.search(r"[!@#$%^&*()_+\-=\[\]{}|;:,.<>?]", pw):
        raise ValidationError(_l("Password must contain at least one special character (!@#$%^&* etc.)."))


class RegistrationForm(FlaskForm):
    username = StringField(_l("Username"), validators=[DataRequired(), Length(min=3, max=80)])
    email = StringField(_l("Email"), validators=[DataRequired(), Email()])
    password = PasswordField(_l("Password"), validators=[DataRequired(), Length(min=8), _strong_password])
    confirm_password = PasswordField(
        _l("Confirm Password"), validators=[DataRequired(), EqualTo("password")]
    )
    role = RadioField(
        _l("Register as"),
        choices=[("patient", _l("Patient")), ("doctor", _l("Doctor"))],
        default="patient",
        validators=[DataRequired()],
    )
    submit = SubmitField(_l("Register"))

    def validate_username(self, username):
        from ..models.user import User
        if User.query.filter_by(username=username.data).first():
            raise ValidationError(_l("This username is not available."))

    def validate_email(self, email):
        from ..models.user import User
        if User.query.filter_by(email=email.data).first():
            raise ValidationError(_l("This email is not available."))


class ChangePasswordForm(FlaskForm):
    new_password = PasswordField(
        _l("New Password"), validators=[DataRequired(), Length(min=8), _strong_password]
    )
    confirm_password = PasswordField(
        _l("Confirm New Password"), validators=[DataRequired(), EqualTo("new_password")]
    )
    submit = SubmitField(_l("Set New Password"))


class LoginForm(FlaskForm):
    email = StringField(_l("Email"), validators=[DataRequired(), Email()])
    password = PasswordField(_l("Password"), validators=[DataRequired()])
    remember = BooleanField(_l("Remember Me"))
    submit = SubmitField(_l("Login"))


class ElevateForm(FlaskForm):
    password = PasswordField(_l("Your Password"), validators=[DataRequired()])
    submit = SubmitField(_l("Confirm Identity"))


class SettingsPasswordForm(FlaskForm):
    current_password = PasswordField(_l("Current Password"), validators=[DataRequired()])
    new_password = PasswordField(
        _l("New Password"), validators=[DataRequired(), Length(min=8), _strong_password]
    )
    confirm_password = PasswordField(
        _l("Confirm New Password"), validators=[DataRequired(), EqualTo("new_password")]
    )
    submit = SubmitField(_l("Update Password"))
