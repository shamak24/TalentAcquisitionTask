FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
EXPOSE 8000
# Tables are created automatically on startup; demo data is NOT loaded.
# Create your first admin once with:  docker compose exec app python -m scripts.create_admin --email ... --name "..."
# --proxy-headers lets the app see https when it runs behind a host's load balancer / reverse proxy.
# Keep a single worker: the built-in reminder/expiry job runs inside each worker process.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --proxy-headers --forwarded-allow-ips='*'"]
