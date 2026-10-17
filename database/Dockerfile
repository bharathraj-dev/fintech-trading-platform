FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

WORKDIR /app

COPY requirements.txt /app/database/requirements.txt
RUN pip install --no-cache-dir --disable-pip-version-check -r /app/database/requirements.txt

COPY . /app/database
WORKDIR /app/database

CMD ["alembic", "upgrade", "head"]
