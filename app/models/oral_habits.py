from ..extensions import db


class OralHabits(db.Model):
    __tablename__ = "oral_habits"

    id         = db.Column(db.Integer, primary_key=True)
    patient_id = db.Column(db.Integer, db.ForeignKey("users.id"), unique=True, nullable=False)

    # Feeding
    breastfeeding_duration = db.Column(db.String(10),  nullable=True)  # never/0-6m/6-12m/>12m
    bottle_feeding         = db.Column(db.Boolean,      nullable=True)
    sleeping_with_bottle   = db.Column(db.Boolean,      nullable=True)
    sweetened_milk         = db.Column(db.Boolean,      nullable=True)
    night_feeding          = db.Column(db.Boolean,      nullable=True)

    # Diet
    daily_sugar_frequency  = db.Column(db.String(10),  nullable=True)  # never/1-2/3-4/5+
    snacking_between_meals = db.Column(db.Boolean,      nullable=True)
    sugary_drinks          = db.Column(db.Boolean,      nullable=True)

    # Oral hygiene
    brushing_start_age        = db.Column(db.String(10), nullable=True)  # <1yr/1-2yr/2-3yr/>3yr/never
    brushing_frequency        = db.Column(db.String(10), nullable=True)  # never/once/twice/3plus
    who_brushes               = db.Column(db.String(10), nullable=True)  # child/parent/both
    fluoride_toothpaste       = db.Column(db.Boolean,    nullable=True)
    toothpaste_amount         = db.Column(db.String(10), nullable=True)  # none/smear/pea/adult
    floss_use                 = db.Column(db.Boolean,    nullable=True)
    fluoride_varnish_history  = db.Column(db.Boolean,    nullable=True)

    updated_at = db.Column(db.DateTime, nullable=True)

    patient = db.relationship("User", backref=db.backref("oral_habits", uselist=False))

    def __repr__(self):
        return f"<OralHabits patient_id={self.patient_id}>"
