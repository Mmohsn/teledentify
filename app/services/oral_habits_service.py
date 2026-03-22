from datetime import datetime, timezone
from ..models.oral_habits import OralHabits
from ..extensions import db


def get_or_create_oral_habits(patient_id):
    oh = OralHabits.query.filter_by(patient_id=patient_id).first()
    if not oh:
        oh = OralHabits(patient_id=patient_id)
    return oh


def save_oral_habits(patient_id, data):
    oh = get_or_create_oral_habits(patient_id)
    for key, value in data.items():
        setattr(oh, key, value)
    oh.updated_at = datetime.now(timezone.utc)
    if not oh.id:
        db.session.add(oh)
    db.session.commit()
    return oh
