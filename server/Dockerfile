FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends libreoffice-writer && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY server/requirements.txt /app/server/requirements.txt
RUN pip install --no-cache-dir -r /app/server/requirements.txt
COPY server /app/server
# Bind to loopback by default. To expose: put behind an authenticated HTTPS reverse proxy.
CMD ["uvicorn", "server.main:app", "--host", "127.0.0.1", "--port", "8000"]
