FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    VISIONLINE_DEPLOYMENT_MODE=web \
    VISIONLINE_DB_ENGINE=sqlite \
    VISIONLINE_SQLITE_PATH=/data/visionline.sqlite3

WORKDIR /app

RUN groupadd --system appuser && useradd --system --gid appuser --create-home appuser

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt waitress

COPY . .

RUN mkdir -p /data && python manage.py collectstatic --noinput && chown -R appuser:appuser /app /data

USER appuser

EXPOSE 8000

CMD ["sh", "-c", "python manage.py migrate --noinput && python manage.py seed_demo && waitress-serve --host=0.0.0.0 --port=${PORT:-8000} --trusted-proxy=* --trusted-proxy-count=1 --trusted-proxy-headers='x-forwarded-proto x-forwarded-for' visionline.wsgi:application"]
