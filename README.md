# Teledentify — Pediatric Dental AI Platform

Teledentify is a production-ready Flask web application that uses AI models to support pediatric dental care. It provides three AI-powered diagnostic services, a full patient–doctor management system, appointment booking, medical records, and a multilingual interface (English / Arabic).

---

## Features

### AI Services
- **Dental Anxiety Prediction** — Sklearn model predicts whether a child is likely to experience dental anxiety, based on demographic and socioeconomic factors.
- **Uncooperative Behavior Prediction** — Sklearn model classifies the likelihood of uncooperative behavior during treatment.
- **Caries Detection** — Three YOLO models analyze an uploaded dental photo to detect cavities, missing teeth, and fillings, with annotated result images.

### Patient Portal
- Register, log in, and complete a health profile (demographics, medical history, dental history, oral habits).
- Browse active doctors, send join requests, and switch doctors.
- Book, view, and cancel appointments (24-hour cancellation window enforced).
- View full prediction history with downloadable caries result images.
- Rate doctors after completed appointments.

### Doctor Portal
- Review and approve or reject patient join requests (configurable patient capacity).
- Manage appointment slots, availability days, and booking duration.
- View patient profiles, medical histories, and AI prediction history.
- Create and update medical records with optional file attachments.
- Export patient data to CSV.

### Admin Panel
- Approve or reject pending doctor registrations.
- Suspend/activate doctors and patients; suspend auto-cancels upcoming appointments.
- Promote doctors to Admin Doctor role.
- Reassign or unassign patients between doctors.
- Reset user passwords (generates a temporary password with forced change on next login).
- Delete accounts with full cascading data cleanup.
- System statistics dashboard (predictions breakdown, appointments, profile completion, ratings).
- CSV exports: Users, AI Predictions, Caries Results, Appointments, Medical Records, Doctor Profiles (streamed — no memory spike on large datasets).
- Bulk caries image ZIP export.

### Security & Infrastructure
- CSRF protection on all forms (Flask-WTF).
- Google reCAPTCHA v2 on all AI submission forms.
- Rate limiting on all endpoints (Flask-Limiter + Redis).
- Per-user password versioning — password change invalidates all active sessions on every device.
- Role-based access control: `patient`, `doctor_active`, `admin_doctor`, `admin`.
- HSTS, CSP, X-Frame-Options, and other security headers.
- SHA-256 integrity verification on sklearn model files at startup.
- Audit logging for admin actions, exports, and searches (PII-safe: query lengths logged, not content).
- Sentry integration for error tracking.

### Internationalisation
- Full bilingual support: English and Arabic.
- All patient-facing, doctor-facing, and admin-facing strings translated.
- RTL layout support for Arabic via `lang` attribute and CSS direction.

---

## Tech Stack

| Layer | Technology |
|---|---|
| Backend | Python 3.11, Flask 2.3 |
| Database | PostgreSQL 16 + Flask-SQLAlchemy + Alembic migrations |
| Caching | Redis 7 + Flask-Caching |
| AI / ML | scikit-learn 1.4, Ultralytics YOLO (YOLOv8), OpenCV, NumPy |
| Auth | Flask-Login, Flask-Bcrypt, Flask-WTF |
| i18n | Flask-Babel (English + Arabic) |
| Rate Limiting | Flask-Limiter |
| Error Tracking | Sentry SDK |
| Web Server | Gunicorn (WSGI) |
| Reverse Proxy | Nginx (TLS termination, static file serving) |
| Containerisation | Docker + Docker Compose |

---

## Project Structure

```
teledentify/
├── app/
│   ├── __init__.py                 # App factory, extensions, context processors
│   ├── config.py                   # Environment-based configuration
│   ├── extensions.py               # db, login_manager, bcrypt, cache, limiter
│   │
│   ├── models/
│   │   ├── user.py                 # User (patients, doctors, admins)
│   │   ├── prediction.py           # AI prediction records
│   │   ├── appointment.py          # Appointment bookings
│   │   ├── patient_doctor_request.py
│   │   ├── doctor_profile.py       # DoctorProfile, DoctorRating
│   │   ├── patient_profile.py
│   │   ├── medical_history.py
│   │   ├── dental_history.py
│   │   ├── oral_habits.py
│   │   └── medical_record.py
│   │
│   ├── routes/
│   │   ├── pages.py                # Public pages (landing, services, about, contact)
│   │   ├── ai_routes.py            # AI prediction endpoints + caries image download
│   │   ├── patient_routes.py       # Patient dashboard, doctors list, appointments
│   │   ├── doctor_routes.py        # Doctor dashboard, requests, records, export
│   │   ├── admin_routes.py         # Admin panel, exports, user management
│   │   └── medical_routes.py       # Medical/dental history forms
│   │
│   ├── services/
│   │   ├── prediction_service.py   # Sklearn + YOLO inference, image saving
│   │   ├── patient_service.py      # Doctor search, appointments, requests
│   │   ├── doctor_service.py       # Patient management, stats, search
│   │   ├── admin_service.py        # Stats, CSV exports, user admin actions
│   │   ├── auth_service.py
│   │   ├── medical_service.py
│   │   ├── dental_history_service.py
│   │   ├── oral_habits_service.py
│   │   ├── medical_record_service.py
│   │   └── export_service.py       # Doctor-side CSV export
│   │
│   ├── auth/
│   │   ├── routes.py               # Login, register, password change, reCAPTCHA verify
│   │   ├── decorators.py           # patient_required, doctor_required, admin_required
│   │   ├── forms.py
│   │   └── utils.py
│   │
│   ├── utils/
│   │   ├── model_loader.py         # Sklearn model registry with SHA-256 checksum verification
│   │   ├── model_checksums.json    # Expected file hashes (regenerated on intentional update)
│   │   └── safe_cache.py
│   │
│   ├── forms/
│   │   └── doctor_profile_form.py
│   │
│   ├── templates/
│   │   ├── layout/base.html        # Shared layout, navbar, footer, locale switcher
│   │   ├── index.html              # Landing page
│   │   ├── auth/                   # Login, register, password, pending approval
│   │   ├── patient/                # Dashboard, doctors list, booking, public profile
│   │   ├── doctor/                 # Dashboard, requests, profile, appointments, records
│   │   ├── admin/                  # Dashboard, doctors/patients lists, statistics
│   │   ├── ai-services/            # Prediction forms and result templates (3 services)
│   │   ├── medical/                # Medical/dental/oral history forms
│   │   └── errors/                 # 403, 404, 500
│   │
│   ├── static/
│   │   ├── css/                    # styles.css, admin.css, forms_style.css, etc.
│   │   ├── js/                     # script.js, translation.js
│   │   └── images/                 # Logo, hero, instruction photos
│   │
│   └── translations/
│       └── ar/LC_MESSAGES/         # Arabic .po / .mo translation files
│
├── ai_models/
│   ├── DentalAnxietyModel/         # Sklearn model + scaler + feature list
│   ├── UncooperativeBehaviorModel/ # Sklearn model + scaler + feature list
│   └── CariesDetectionModel/       # 3× YOLO .pt weights files
│
├── migrations/                     # Alembic migration history
├── uploads/caries/                 # Per-prediction caries image storage (gitignored)
│
├── Dockerfile
├── docker-compose.yml              # web + nginx + postgres + redis
├── nginx.conf                      # Reverse proxy, SSL, static file serving
├── gunicorn.conf.py
├── babel.cfg
├── requirements.txt
├── .env.example
└── run.py                          # Development entry point
```

---

## Local Development Setup

### Prerequisites
- Python 3.11+
- PostgreSQL 16 (or use Docker Compose)
- Redis (or use Docker Compose)

### 1. Clone and install

```bash
git clone <repo-url>
cd teledentify
pip install -r requirements.txt
```

### 2. Configure environment

```bash
cp .env.example .env
# Edit .env and fill in:
#   SECRET_KEY        — generate with: python -c "import secrets; print(secrets.token_hex(64))"
#   DATABASE_URL      — PostgreSQL connection string
#   REDIS_URL         — Redis connection string
#   RECAPTCHA_SITE_KEY / RECAPTCHA_SECRET_KEY — from https://www.google.com/recaptcha/admin
```

### 3. Place AI model files

```
ai_models/
├── DentalAnxietyModel/
│   ├── Dental-Anxiety-ReducedModel.pkl
│   ├── scaler.pkl
│   └── selected_features.pkl
├── UncooperativeBehaviorModel/
│   ├── Behavior-ReducedModel.pkl
│   ├── scaler_behavior.pkl
│   └── selected_features_behavior.pkl
└── CariesDetectionModel/
    ├── model1.pt
    ├── model2.pt
    └── model3.pt
```

Then generate the integrity checksums (run once after placing models):

```bash
flask shell
>>> from app.utils.model_loader import generate_checksums; generate_checksums()
```

### 4. Run database migrations

```bash
flask db upgrade
```

### 5. Create the first admin account

```bash
python create_admin.py
```

### 6. Compile translations

```bash
pybabel compile -f -i app/translations/ar/LC_MESSAGES/messages.po \
                   -o app/translations/ar/LC_MESSAGES/messages.mo
```

### 7. Start the development server

```bash
python run.py
# App available at http://localhost:5000
```

---

## Docker Deployment

```bash
cp .env.example .env
# Fill in SECRET_KEY, POSTGRES_PASSWORD, RECAPTCHA keys, SENTRY_DSN (optional)

docker compose up -d --build
flask db upgrade        # run inside the web container on first deploy
python create_admin.py  # run inside the web container on first deploy
```

For HTTPS, obtain a certificate with Certbot and update `nginx.conf` with your domain. The `docker-compose.yml` includes a `certbot_conf` volume for Let's Encrypt certificate storage.

---

## Environment Variables

| Variable | Required | Description |
|---|---|---|
| `SECRET_KEY` | Yes | Flask secret key (min 64 random bytes) |
| `DATABASE_URL` | Yes | PostgreSQL connection string |
| `REDIS_URL` | Yes | Redis connection string |
| `RECAPTCHA_SITE_KEY` | Yes | Google reCAPTCHA v2 site key |
| `RECAPTCHA_SECRET_KEY` | Yes | Google reCAPTCHA v2 secret key |
| `POSTGRES_PASSWORD` | Docker only | Password for the Docker Postgres container |
| `SENTRY_DSN` | No | Sentry DSN for error tracking (leave blank to disable) |
| `LOG_PATH` | No | Log file path (defaults to `app.log`; use `/tmp/app.log` in containers) |

---

## User Roles

| Role | Description |
|---|---|
| `patient` | Registered patient — accesses AI services and patient portal |
| `doctor_active` | Approved doctor — manages patients, appointments, and records |
| `admin_doctor` | Doctor with admin privileges — full access to both portals |
| `admin` | Platform administrator — no AI service access, admin panel only |
| `doctor_pending` | Doctor awaiting admin approval — read-only pending screen |

---

## Adding Translations

```bash
# Extract new strings
pybabel extract -F babel.cfg -o messages.pot .

# Update existing .po file
pybabel update -i messages.pot -d app/translations

# Edit app/translations/ar/LC_MESSAGES/messages.po
# then compile:
pybabel compile -f -d app/translations
```

---

## Database Migrations

```bash
# After modifying a model:
flask db migrate -m "describe the change"
flask db upgrade

# Rollback one version:
flask db downgrade
```
