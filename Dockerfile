# One small image: Python, three packages and the app folder.
# Python 3.13 on purpose: every package in requirements.txt ships ready-made builds for it.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /srv

# The packages first, so that a code change does not download them again.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

# Run as a normal user. /srv/data is only used when DATABASE_URL points to a SQLite file.
RUN useradd --create-home appuser && mkdir /srv/data && chown appuser /srv/data
USER appuser

# Cloud Run tells the container its port in $PORT.
# One worker: the locks per conversation and the pacing of TMS calls live inside one process.
# Sixteen threads: several chats can wait on the TMS at the same time.
CMD exec gunicorn --bind "0.0.0.0:${PORT:-8080}" --workers 1 --threads 16 --timeout 120 app.main:app
