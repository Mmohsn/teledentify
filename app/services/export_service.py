import csv
import io

import pandas as pd
from sqlalchemy.orm import joinedload, selectinload

from .doctor_service import get_doctor_patients
from ..models.user import User
from ..models.prediction import Prediction
from ..models.medical_record import MedicalRecord


# ── Helpers ────────────────────────────────────────────────────

def _bool_str(v):
    """Convert True/False/None to human-readable string."""
    if v is True:   return "Yes"
    if v is False:  return "No"
    return ""


def _csv_safe(value):
    """Prefix formula-triggering characters to prevent CSV injection in spreadsheets."""
    s = str(value) if value is not None else ""
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s


def _patient_ids(doctor_id):
    return [p.id for p in get_doctor_patients(doctor_id)]


def _csv_writer():
    """Return (writer, buf) where buf is a BytesIO with UTF-8 BOM for Excel/Arabic compat."""
    buf = io.BytesIO()
    wrapper = io.TextIOWrapper(buf, encoding="utf-8-sig", newline="")
    writer = csv.writer(wrapper)
    return writer, wrapper, buf


def _csv_bytes(wrapper, buf):
    """Flush the TextIOWrapper and return the raw UTF-8-BOM bytes."""
    wrapper.flush()
    return buf.getvalue()


# ── Patients ───────────────────────────────────────────────────

def export_doctor_patients_csv(doctor_id):
    patients = (
        User.query
        .filter_by(doctor_id=doctor_id, role="patient")
        .options(joinedload(User.profile))
        .order_by(User.created_at.desc())
        .all()
    )
    writer, wrapper, buf = _csv_writer()
    writer.writerow([
        "patient_id", "registered",
        "age", "sex", "nationality", "birth_order", "num_siblings",
        "parent_education", "household_income", "residence_type",
    ])
    for p in patients:
        pr = p.profile
        writer.writerow([
            p.id, p.created_at,
            pr.age            if pr else "",
            _csv_safe(pr.sex            if pr else ""),
            _csv_safe(pr.nationality    if pr else ""),
            pr.birth_order    if pr else "",
            pr.number_of_siblings if pr else "",
            _csv_safe(pr.parent_education   if pr else ""),
            _csv_safe(pr.household_income   if pr else ""),
            _csv_safe(pr.residence_type     if pr else ""),
        ])
    return _csv_bytes(wrapper, buf)


# ── Predictions ────────────────────────────────────────────────

def export_doctor_predictions_csv(doctor_id):
    """Export anxiety & behavior predictions only (not caries) for this doctor's patients."""
    ids = _patient_ids(doctor_id)
    if not ids:
        rows = []
    else:
        rows = (
            Prediction.query
            .filter(
                Prediction.user_id.in_(ids),
                Prediction.service_type.in_(["anxiety", "behavior"]),
            )
            .options(joinedload(Prediction.user))
            .order_by(Prediction.created_at.desc())
            .all()
        )
    writer, wrapper, buf = _csv_writer()
    writer.writerow([
        "prediction_id", "patient_id",
        "service_type", "result_label", "confidence", "created_at",
    ])
    for pred in rows:
        writer.writerow([
            pred.id, pred.user_id,
            pred.service_type, pred.result_label,
            pred.confidence if pred.confidence is not None else "",
            pred.created_at,
        ])
    return _csv_bytes(wrapper, buf)


def export_doctor_caries_csv(doctor_id):
    """Export caries and crown/missing detection results for this doctor's patients."""
    ids = _patient_ids(doctor_id)
    if not ids:
        rows = []
    else:
        rows = (
            Prediction.query
            .filter(
                Prediction.user_id.in_(ids),
                Prediction.service_type.in_(("caries", "crown_missing")),
            )
            .options(joinedload(Prediction.user))
            .order_by(Prediction.created_at.desc())
            .all()
        )
    writer, wrapper, buf = _csv_writer()
    writer.writerow([
        "prediction_id", "patient_id",
        "service_type", "result_label", "created_at", "has_image",
    ])
    for pred in rows:
        writer.writerow([
            pred.id, pred.user_id,
            pred.service_type, pred.result_label, pred.created_at,
            "Yes" if pred.original_image else "No",
        ])
    return _csv_bytes(wrapper, buf)


# ── Medical Records ────────────────────────────────────────────

def export_doctor_records_csv(doctor_id):
    rows = (
        MedicalRecord.query
        .filter_by(doctor_id=doctor_id)
        .order_by(MedicalRecord.visit_date.desc())
        .all()
    )
    writer, wrapper, buf = _csv_writer()
    writer.writerow([
        "record_id", "patient_id", "visit_date",
        "diagnosis", "treatment", "notes", "attachment", "created_at",
    ])
    for r in rows:
        writer.writerow([
            r.id, r.patient_id, r.visit_date,
            _csv_safe(r.diagnosis or ""), _csv_safe(r.treatment or ""),
            _csv_safe(r.notes or ""), r.attachment or "", r.created_at,
        ])
    return _csv_bytes(wrapper, buf)


# ── Research Dataset (pandas merge) ───────────────────────────

def export_doctor_research_csv(doctor_id):
    patients = (
        User.query
        .filter_by(doctor_id=doctor_id, role="patient")
        .options(
            joinedload(User.profile),
            joinedload(User.medical_history),
            joinedload(User.oral_habits),
            joinedload(User.dental_history),
            selectinload(User.predictions),
        )
        .order_by(User.created_at.desc())
        .all()
    )
    if not patients:
        return "No data available\n".encode("utf-8-sig")

    rows = []
    for p in patients:
        pr = p.profile
        mh = p.medical_history
        oh = p.oral_habits
        dh = p.dental_history

        # Latest anxiety & behavior predictions
        preds = sorted(p.predictions, key=lambda x: x.created_at, reverse=True)
        anxiety  = next((x.result_label for x in preds if x.service_type == "anxiety"),  "")
        behavior = next((x.result_label for x in preds if x.service_type == "behavior"), "")

        rows.append({
            # Identity — no name/email (re-identification risk)
            "patient_id":      p.id,
            # Profile
            "age":             pr.age if pr else None,
            "sex":             _csv_safe(pr.sex if pr else ""),
            "nationality":     _csv_safe(pr.nationality if pr else ""),
            "birth_order":     pr.birth_order if pr else None,
            "num_siblings":    pr.number_of_siblings if pr else None,
            "parent_education": _csv_safe(pr.parent_education if pr else ""),
            "household_income": _csv_safe(pr.household_income if pr else ""),
            "residence_type":   _csv_safe(pr.residence_type if pr else ""),
            # Medical history
            "premature_birth":              _bool_str(mh.premature_birth if mh else None),
            "systemic_disease":             _csv_safe(mh.systemic_disease if mh else ""),
            "medications_affecting_saliva": _bool_str(mh.medications_affecting_saliva if mh else None),
            "special_healthcare_needs":     _bool_str(mh.special_healthcare_needs if mh else None),
            "mouth_breathing":              _bool_str(mh.mouth_breathing if mh else None),
            # Oral habits — feeding
            "breastfeeding_duration":  _csv_safe(oh.breastfeeding_duration if oh else ""),
            "bottle_feeding":          _bool_str(oh.bottle_feeding if oh else None),
            "sleeping_with_bottle":    _bool_str(oh.sleeping_with_bottle if oh else None),
            "sweetened_milk":          _bool_str(oh.sweetened_milk if oh else None),
            "night_feeding":           _bool_str(oh.night_feeding if oh else None),
            # Oral habits — diet
            "daily_sugar_frequency":   _csv_safe(oh.daily_sugar_frequency if oh else ""),
            "snacking_between_meals":  _bool_str(oh.snacking_between_meals if oh else None),
            "sugary_drinks":           _bool_str(oh.sugary_drinks if oh else None),
            # Oral habits — hygiene
            "brushing_start_age":      _csv_safe(oh.brushing_start_age if oh else ""),
            "brushing_frequency":      _csv_safe(oh.brushing_frequency if oh else ""),
            "who_brushes":             _csv_safe(oh.who_brushes if oh else ""),
            "fluoride_toothpaste":     _bool_str(oh.fluoride_toothpaste if oh else None),
            "toothpaste_amount":       _csv_safe(oh.toothpaste_amount if oh else ""),
            "floss_use":               _bool_str(oh.floss_use if oh else None),
            "fluoride_varnish_history": _bool_str(oh.fluoride_varnish_history if oh else None),
            # Dental history
            "previous_dental_visit": _csv_safe(dh.previous_dental_visit if dh else ""),
            "visit_reason":          _csv_safe(dh.visit_reason if dh else ""),
            "fillings_history":      _bool_str(dh.fillings_history if dh else None),
            "extractions_history":   _bool_str(dh.extractions_history if dh else None),
            "pulp_therapy":          _bool_str(dh.pulp_therapy if dh else None),
            "steel_crowns":          _bool_str(dh.steel_crowns if dh else None),
            "recent_dental_pain":    _bool_str(dh.recent_dental_pain if dh else None),
            # AI predictions
            "anxiety_result":  _csv_safe(anxiety),
            "behavior_result": _csv_safe(behavior),
        })

    df = pd.DataFrame(rows)
    return df.to_csv(index=False).encode("utf-8-sig")
