from .. import db
from ..models.medical_record import MedicalRecord


def get_patient_records(patient_id):
    from ..models.user import User
    if not User.query.filter_by(id=patient_id, role="patient").first():
        return []
    return (
        MedicalRecord.query
        .filter_by(patient_id=patient_id)
        .order_by(MedicalRecord.visit_date.desc())
        .all()
    )


def get_record(record_id, patient_id):
    """Return record only if it belongs to the given patient."""
    return MedicalRecord.query.filter_by(id=record_id, patient_id=patient_id).first()


def save_record(data, record=None):
    """Create a new record or update an existing one."""
    if record is None:
        record = MedicalRecord()
        db.session.add(record)
    for key, value in data.items():
        setattr(record, key, value)
    db.session.commit()
    return record
