FROM python:3.11-slim

# System deps needed by opencv-headless and psycopg2
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1 libglib2.0-0 libpq-dev git \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Compile translations
RUN pybabel compile -d app/translations

# Uploads written here — mount a persistent volume over this path
RUN mkdir -p /app/uploads/caries /app/uploads/records /app/uploads/doctor_profiles

COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

ENV PORT=8080

# Runs migrations then starts Gunicorn
CMD ["/entrypoint.sh"]
