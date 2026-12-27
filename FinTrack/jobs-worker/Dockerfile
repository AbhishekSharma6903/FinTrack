FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Long-running process. The entrypoint starts APScheduler and blocks.
CMD ["python", "-u", "worker.py"]
