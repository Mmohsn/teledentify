from datetime import datetime, timezone
from .. import db
from ..models.dental_history import DentalHistory


def get_or_create_dental_history(patient_id):
    dh = DentalHistory.query.filter_by(patient_id=patient_id).first()
    if not dh:
        dh = DentalHistory(patient_id=patient_id)
    return dh


def save_dental_history(patient_id, data):
    dh = get_or_create_dental_history(patient_id)
    for key, value in data.items():
        setattr(dh, key, value)
    dh.updated_at = datetime.now(timezone.utc)
    if not dh.id:
        db.session.add(dh)
    db.session.commit()
    return dh
