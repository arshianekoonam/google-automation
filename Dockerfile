FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src/ ./src/
COPY apps_script/ ./apps_script/
COPY assets/ ./assets/

RUN mkdir -p /app/data /app/logs

CMD ["python", "-u", "-m", "src.main"]
