FROM python:3.12-slim

WORKDIR /app

# Build deps are only needed for psycopg2-binary wheels on some platforms;
# the -slim image has enough for the wheel to install cleanly.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Default entry: run all pending migrations then exit. Compose uses
# `service_completed_successfully` on this to gate the server containers.
CMD ["alembic", "upgrade", "head"]
