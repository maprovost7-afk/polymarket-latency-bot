FROM python:3.12-slim

# Deploy in Stockholm (Fly.io arn region) or Hetzner Helsinki
# EU IP required — Polymarket is geofenced from US

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Health check — confirms process is alive
HEALTHCHECK --interval=30s --timeout=10s --start-period=15s \
  CMD python3 -c "import os; assert os.path.exists('/tmp/bot_alive')" || exit 1

CMD ["python3", "main.py"]
