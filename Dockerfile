FROM python:3.12-slim

# Deploy in Stockholm (Fly.io arn region) — EU IP required for Polymarket geofence bypass

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Expose dashboard port
EXPOSE 8080

# Health check via HTTP
HEALTHCHECK --interval=30s --timeout=10s --start-period=20s \
  CMD python3 -c "import urllib.request; urllib.request.urlopen('http://localhost:8080/health')" || exit 1

CMD ["python3", "main.py"]
