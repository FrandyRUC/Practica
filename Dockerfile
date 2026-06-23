FROM python:3.11-slim

RUN apt-get update && \
    apt-get install -y --no-install-recommends ffmpeg && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

ENV DATA_DIR=/app/data \
    DATABASE=/app/data/progress.db

EXPOSE 9090

CMD ["gunicorn", "app:app", \
     "--bind", "0.0.0.0:9090", \
     "--workers", "2", \
     "--threads", "4", \
     "--timeout", "600"]
