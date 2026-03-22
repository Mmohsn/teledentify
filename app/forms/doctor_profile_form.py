from flask_wtf import FlaskForm
from flask_wtf.file import FileField, FileAllowed
from flask_babel import lazy_gettext as _l
from wtforms import (
    StringField, IntegerField, FloatField, TextAreaField, SelectField, SubmitField,
)
from wtforms.validators import Optional, Length, Email, NumberRange


class DoctorProfileForm(FlaskForm):

    # ── Basic ───────────────────────────────────────────────────────
    full_name = StringField(
        _l("Full Name"),
        validators=[Optional(), Length(max=120)],
    )
    medical_title = StringField(
        _l("Medical Title"),
        validators=[Optional(), Length(max=60)],
        description=_l("e.g. Consultant, Specialist"),
    )
    specialty = StringField(
        _l("Specialty"),
        validators=[Optional(), Length(max=120)],
        description=_l("e.g. Pediatric Dentistry"),
    )
    gender = SelectField(
        _l("Gender"),
        choices=[("", "—"), ("Male", _l("Male")), ("Female", _l("Female")), ("Other", _l("Other"))],
        validators=[Optional()],
    )
    languages = StringField(
        _l("Languages"),
        validators=[Optional(), Length(max=200)],
        description=_l("Comma-separated, e.g. English, Arabic"),
    )

    # ── Professional ────────────────────────────────────────────────
    years_of_experience = IntegerField(
        _l("Years of Experience"),
        validators=[Optional(), NumberRange(min=0, max=60)],
    )
    hospital_name = StringField(
        _l("Hospital / Clinic"),
        validators=[Optional(), Length(max=200)],
    )
    license_number = StringField(
        _l("License Number"),
        validators=[Optional(), Length(max=60)],
    )

    # ── Education ───────────────────────────────────────────────────
    degree = StringField(
        _l("Degree"),
        validators=[Optional(), Length(max=60)],
        description=_l("e.g. BDS, MDS, DDS"),
    )
    university = StringField(
        _l("University / Institution"),
        validators=[Optional(), Length(max=200)],
    )
    graduation_year = IntegerField(
        _l("Graduation Year"),
        validators=[Optional(), NumberRange(min=1950, max=2100)],
    )
    additional_training = TextAreaField(
        _l("Additional Training"),
        validators=[Optional(), Length(max=1000)],
    )

    # ── Availability & Booking ──────────────────────────────────────
    available_days = StringField(
        _l("Available Days"),
        validators=[Optional(), Length(max=200)],
    )
    time_slots = StringField(
        _l("Time Slots"),
        validators=[Optional(), Length(max=200)],
    )
    appointment_duration = IntegerField(
        _l("Appointment Duration"),
        validators=[Optional(), NumberRange(min=5, max=240)],
    )
    consultation_fees = FloatField(
        _l("Consultation Fees"),
        validators=[Optional(), NumberRange(min=0)],
    )
    max_patients = IntegerField(
        _l("Patient Capacity"),
        validators=[Optional(), NumberRange(min=1, max=9999)],
        description=_l("Maximum number of patients you can accept. Approve button is disabled when full."),
    )

    # ── Contact ─────────────────────────────────────────────────────
    phone = StringField(
        _l("Phone Number"),
        validators=[Optional(), Length(max=30)],
    )
    contact_email = StringField(
        _l("Contact Email"),
        validators=[Optional(), Email(), Length(max=120)],
    )

    # ── Photo ───────────────────────────────────────────────────────
    profile_picture = FileField(
        _l("Profile Photo"),
        validators=[
            FileAllowed(["jpg", "jpeg", "png"], _l("JPEG or PNG only.")),
            Optional(),
        ],
    )

    submit = SubmitField(_l("Save Profile"))
