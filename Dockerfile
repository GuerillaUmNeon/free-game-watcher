FROM python:3.12-alpine

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

COPY --chown=10001:10001 watcher.py /app/watcher.py

RUN addgroup -S app && adduser -S -G app -u 10001 app \
    && mkdir -p /data \
    && chown -R app:app /app /data

USER app

VOLUME ["/data"]

CMD ["python", "-u", "/app/watcher.py"]
