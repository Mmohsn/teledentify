from datetime import datetime, timezone
from ..models.medical_history import MedicalHistory
from ..extensions import db


def get_or_create_medical_history(patient_id):
    mh = MedicalHistory.query.filter_by(patient_id=patient_id).first()
    if not mh:
        mh = MedicalHistory(patient_id=patient_id)
    return mh


def save_medical_history(patient_id, data):
    mh = get_or_create_medical_history(patient_id)
    for key, value in data.items():
        setattr(mh, key, value)
    mh.updated_at = datetime.now(timezone.utc)
    if not mh.id:
        db.session.add(mh)
    db.session.commit()
    return mh
