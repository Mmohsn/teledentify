from flask import Blueprint, render_template, redirect, url_for, flash, abort, request
from flask_login import current_user
from flask_wtf import FlaskForm
from flask_babel import lazy_gettext as _l
from wtforms import StringField, SelectField, SubmitField
from wtforms.validators import Optional, Length

from ..auth.decorators import patient_required, doctor_required
from ..services.medical_service import get_or_create_medical_history, save_medical_history
from ..services.oral_habits_service import get_or_create_oral_habits, save_oral_habits
from ..services.doctor_service import get_patient_with_predictions
from ..services.dental_history_service import get_or_create_dental_history, save_dental_history

medical_bp = Blueprint("medical", __name__, url_prefix="/medical")

# ── Shared helpers ────────────────────────────────────────────
_YESNO = [
    ("",      _l("-- Select --")),
    ("true",  _l("Yes")),
    ("false", _l("No")),
]


def _yn(v):
    """Convert 'true'/'false'/'' string → True/False/None."""
    if v == "true":  return True
    if v == "false": return False
    return None


def _to_yn(v):
    """Convert True/False/None → 'true'/'false'/''."""
    if v is True:  return "true"
    if v is False: return "false"
    return ""


# ════════════════════════════════════════════════════════════════
# MEDICAL HISTORY
# ════════════════════════════════════════════════════════════════

class MedicalHistoryForm(FlaskForm):
    premature_birth = SelectField(
        _l("Premature Birth"),
        choices=_YESNO, validators=[Optional()]
    )
    systemic_disease = StringField(
        _l("Systemic Disease"),
        validators=[Optional(), Length(max=200)],
        render_kw={"placeholder": _l("e.g. Diabetes, Asthma — leave blank if none")}
    )
    medications_affecting_saliva = SelectField(
        _l("Medications Affecting Saliva"),
        choices=_YESNO, validators=[Optional()]
    )
    special_healthcare_needs = SelectField(
        _l("Special Healthcare Needs"),
        choices=_YESNO, validators=[Optional()]
    )
    mouth_breathing = SelectField(
        _l("Mouth Breathing"),
        choices=_YESNO, validators=[Optional()]
    )
    submit = SubmitField(_l("Save Medical History"))


def _load_form(mh):
    form = MedicalHistoryForm()
    form.premature_birth.data              = _to_yn(mh.premature_birth)
    form.medications_affecting_saliva.data = _to_yn(mh.medications_affecting_saliva)
    form.special_healthcare_needs.data     = _to_yn(mh.special_healthcare_needs)
    form.mouth_breathing.data              = _to_yn(mh.mouth_breathing)
    form.systemic_disease.data             = mh.systemic_disease or ""
    return form


def _extract_data(form):
    return {
        "premature_birth":               _yn(form.premature_birth.data),
        "systemic_disease":              form.systemic_disease.data or None,
        "medications_affecting_saliva":  _yn(form.medications_affecting_saliva.data),
        "special_healthcare_needs":      _yn(form.special_healthcare_needs.data),
        "mouth_breathing":               _yn(form.mouth_breathing.data),
    }


@medical_bp.route("/history", methods=["GET", "POST"])
@patient_required
def history():
    mh = get_or_create_medical_history(current_user.id)
    if request.method == "GET":
        form = _load_form(mh)
    else:
        form = MedicalHistoryForm()
    if form.validate_on_submit():
        save_medical_history(current_user.id, _extract_data(form))
        flash(_l("Medical history saved successfully."), "success")
        return redirect(url_for("medical.history"))
    return render_template("medical/history.html", form=form, mh=mh,
                           active_tab="medical")


@medical_bp.route("/doctor/patient/<int:patient_id>", methods=["GET", "POST"])
@doctor_required
def doctor_view(patient_id):
    patient = get_patient_with_predictions(patient_id, current_user.id)
    if not patient:
        abort(404)
    mh = get_or_create_medical_history(patient_id)
    if request.method == "GET":
        form = _load_form(mh)
    else:
        form = MedicalHistoryForm()
    if form.validate_on_submit():
        save_medical_history(patient_id, _extract_data(form))
        flash(_l("Medical history updated successfully."), "success")
        return redirect(url_for("medical.doctor_view", patient_id=patient_id))
    return render_template("medical/doctor_view.html", form=form, mh=mh,
                           patient=patient, active_tab="medical")


# ════════════════════════════════════════════════════════════════
# ORAL HABITS
# ════════════════════════════════════════════════════════════════

_BREASTFEEDING = [
    ("",      _l("-- Select --")),
    ("never", _l("Never")),
    ("0-6m",  _l("0 – 6 months")),
    ("6-12m", _l("6 – 12 months")),
    (">12m",  _l("> 12 months")),
]

_SUGAR_FREQ = [
    ("",      _l("-- Select --")),
    ("never", _l("Never")),
    ("1-2",   _l("1 – 2 times / day")),
    ("3-4",   _l("3 – 4 times / day")),
    ("5+",    _l("5+ times / day")),
]

_BRUSH_AGE = [
    ("",      _l("-- Select --")),
    ("<1yr",  _l("Before 1 year")),
    ("1-2yr", _l("1 – 2 years")),
    ("2-3yr", _l("2 – 3 years")),
    (">3yr",  _l("After 3 years")),
    ("never", _l("Never started")),
]

_BRUSH_FREQ = [
    ("",      _l("-- Select --")),
    ("never", _l("Never")),
    ("once",  _l("Once / day")),
    ("twice", _l("Twice / day")),
    ("3plus", _l("3+ times / day")),
]

_WHO_BRUSHES = [
    ("",       _l("-- Select --")),
    ("child",  _l("Child alone")),
    ("parent", _l("Parent")),
    ("both",   _l("Child & Parent")),
]

_TOOTHPASTE = [
    ("",      _l("-- Select --")),
    ("none",  _l("None")),
    ("smear", _l("Smear")),
    ("pea",   _l("Pea size")),
    ("adult", _l("Adult amount")),
]

# Fields by storage type (used by _load_oral_form / _extract_oral_data)
_ORAL_BOOL_FIELDS = [
    "bottle_feeding", "sleeping_with_bottle", "sweetened_milk", "night_feeding",
    "snacking_between_meals", "sugary_drinks",
    "fluoride_toothpaste", "floss_use", "fluoride_varnish_history",
]
_ORAL_STR_FIELDS = [
    "breastfeeding_duration", "daily_sugar_frequency",
    "brushing_start_age", "brushing_frequency", "who_brushes", "toothpaste_amount",
]


class OralHabitsForm(FlaskForm):
    # Feeding
    breastfeeding_duration = SelectField(_l("Breastfeeding Duration"),
                                          choices=_BREASTFEEDING, validators=[Optional()])
    bottle_feeding         = SelectField(_l("Bottle Feeding"),
                                          choices=_YESNO, validators=[Optional()])
    sleeping_with_bottle   = SelectField(_l("Sleeping with Bottle"),
                                          choices=_YESNO, validators=[Optional()])
    sweetened_milk         = SelectField(_l("Sweetened Milk"),
                                          choices=_YESNO, validators=[Optional()])
    night_feeding          = SelectField(_l("Night Feeding"),
                                          choices=_YESNO, validators=[Optional()])
    # Diet
    daily_sugar_frequency  = SelectField(_l("Daily Sugar Frequency"),
                                          choices=_SUGAR_FREQ, validators=[Optional()])
    snacking_between_meals = SelectField(_l("Snacking Between Meals"),
                                          choices=_YESNO, validators=[Optional()])
    sugary_drinks          = SelectField(_l("Sugary Drinks"),
                                          choices=_YESNO, validators=[Optional()])
    # Oral hygiene
    brushing_start_age       = SelectField(_l("Brushing Start Age"),
                                            choices=_BRUSH_AGE, validators=[Optional()])
    brushing_frequency       = SelectField(_l("Brushing Frequency"),
                                            choices=_BRUSH_FREQ, validators=[Optional()])
    who_brushes              = SelectField(_l("Who Brushes"),
                                            choices=_WHO_BRUSHES, validators=[Optional()])
    fluoride_toothpaste      = SelectField(_l("Fluoride Toothpaste"),
                                            choices=_YESNO, validators=[Optional()])
    toothpaste_amount        = SelectField(_l("Toothpaste Amount"),
                                            choices=_TOOTHPASTE, validators=[Optional()])
    floss_use                = SelectField(_l("Floss Use"),
                                            choices=_YESNO, validators=[Optional()])
    fluoride_varnish_history = SelectField(_l("Fluoride Varnish History"),
                                            choices=_YESNO, validators=[Optional()])
    submit = SubmitField(_l("Save Diet & Oral Habits"))


def _load_oral_form(oh):
    form = OralHabitsForm()
    for f in _ORAL_BOOL_FIELDS:
        getattr(form, f).data = _to_yn(getattr(oh, f))
    for f in _ORAL_STR_FIELDS:
        getattr(form, f).data = getattr(oh, f) or ""
    return form


def _extract_oral_data(form):
    data = {}
    for f in _ORAL_BOOL_FIELDS:
        data[f] = _yn(getattr(form, f).data)
    for f in _ORAL_STR_FIELDS:
        v = getattr(form, f).data
        data[f] = v if v else None
    return data


@medical_bp.route("/oral-habits", methods=["GET", "POST"])
@patient_required
def oral_habits():
    oh = get_or_create_oral_habits(current_user.id)
    if request.method == "GET":
        form = _load_oral_form(oh)
    else:
        form = OralHabitsForm()
    if form.validate_on_submit():
        save_oral_habits(current_user.id, _extract_oral_data(form))
        flash(_l("Diet & oral habits saved successfully."), "success")
        return redirect(url_for("medical.oral_habits"))
    return render_template("medical/oral_habits.html", form=form, oh=oh,
                           active_tab="oral")


@medical_bp.route("/doctor/patient/<int:patient_id>/oral-habits", methods=["GET", "POST"])
@doctor_required
def doctor_oral_habits(patient_id):
    patient = get_patient_with_predictions(patient_id, current_user.id)
    if not patient:
        abort(404)
    oh = get_or_create_oral_habits(patient_id)
    if request.method == "GET":
        form = _load_oral_form(oh)
    else:
        form = OralHabitsForm()
    if form.validate_on_submit():
        save_oral_habits(patient_id, _extract_oral_data(form))
        flash(_l("Diet & oral habits updated successfully."), "success")
        return redirect(url_for("medical.doctor_oral_habits", patient_id=patient_id))
    return render_template("medical/doctor_oral_habits.html", form=form, oh=oh,
                           patient=patient, active_tab="oral")


# ════════════════════════════════════════════════════════════════
# DENTAL HISTORY
# ════════════════════════════════════════════════════════════════

_DENTAL_VISIT = [
    ("",       _l("-- Select --")),
    ("never",  _l("Never")),
    ("<6m",    _l("Less than 6 months ago")),
    ("6m-1yr", _l("6 months – 1 year ago")),
    ("1-2yr",  _l("1 – 2 years ago")),
    (">2yr",   _l("More than 2 years ago")),
]

_VISIT_REASON = [
    ("",        _l("-- Select --")),
    ("routine", _l("Routine checkup")),
    ("pain",    _l("Pain / emergency")),
    ("trauma",  _l("Trauma")),
    ("other",   _l("Other")),
]

_DENTAL_BOOL_FIELDS = [
    "fillings_history", "extractions_history", "pulp_therapy",
    "steel_crowns", "recent_dental_pain",
]
_DENTAL_STR_FIELDS = ["previous_dental_visit", "visit_reason"]


class DentalHistoryForm(FlaskForm):
    previous_dental_visit = SelectField(_l("Previous Dental Visit"),
                                         choices=_DENTAL_VISIT, validators=[Optional()])
    visit_reason          = SelectField(_l("Visit Reason"),
                                         choices=_VISIT_REASON, validators=[Optional()])
    fillings_history      = SelectField(_l("Fillings History"),
                                         choices=_YESNO, validators=[Optional()])
    extractions_history   = SelectField(_l("Extractions History"),
                                         choices=_YESNO, validators=[Optional()])
    pulp_therapy          = SelectField(_l("Pulp Therapy"),
                                         choices=_YESNO, validators=[Optional()])
    steel_crowns          = SelectField(_l("Steel Crowns"),
                                         choices=_YESNO, validators=[Optional()])
    recent_dental_pain    = SelectField(_l("Recent Dental Pain"),
                                         choices=_YESNO, validators=[Optional()])
    submit = SubmitField(_l("Save Dental History"))


def _load_dental_form(dh):
    form = DentalHistoryForm()
    for f in _DENTAL_BOOL_FIELDS:
        getattr(form, f).data = _to_yn(getattr(dh, f))
    for f in _DENTAL_STR_FIELDS:
        getattr(form, f).data = getattr(dh, f) or ""
    return form


def _extract_dental_data(form):
    data = {}
    for f in _DENTAL_BOOL_FIELDS:
        data[f] = _yn(getattr(form, f).data)
    for f in _DENTAL_STR_FIELDS:
        v = getattr(form, f).data
        data[f] = v if v else None
    return data


@medical_bp.route("/dental-history", methods=["GET", "POST"])
@patient_required
def dental_history():
    dh = get_or_create_dental_history(current_user.id)
    if request.method == "GET":
        form = _load_dental_form(dh)
    else:
        form = DentalHistoryForm()
    if form.validate_on_submit():
        save_dental_history(current_user.id, _extract_dental_data(form))
        flash(_l("Dental history saved successfully."), "success")
        return redirect(url_for("medical.dental_history"))
    return render_template("medical/dental_history.html", form=form, dh=dh,
                           active_tab="dental")


@medical_bp.route("/doctor/patient/<int:patient_id>/dental-history", methods=["GET", "POST"])
@doctor_required
def doctor_dental_history(patient_id):
    patient = get_patient_with_predictions(patient_id, current_user.id)
    if not patient:
        abort(404)
    dh = get_or_create_dental_history(patient_id)
    if request.method == "GET":
        form = _load_dental_form(dh)
    else:
        form = DentalHistoryForm()
    if form.validate_on_submit():
        save_dental_history(patient_id, _extract_dental_data(form))
        flash(_l("Dental history updated successfully."), "success")
        return redirect(url_for("medical.doctor_dental_history", patient_id=patient_id))
    return render_template("medical/doctor_dental_history.html", form=form, dh=dh,
                           patient=patient, active_tab="dental")
