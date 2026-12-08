FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    CAPA_DB_PATH=/app/data/capa.db \
    CAPA_UPLOAD_DIR=/app/uploads

WORKDIR /app

RUN groupadd --system capa && useradd --system --gid capa --home-dir /app --shell /sbin/nologin capa

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY tools ./tools
COPY create_admin.py seed_demo.py README.md ./

RUN mkdir -p /app/data /app/uploads && chown -R capa:capa /app

# Named volumes (declared in docker-compose.yml) are populated from this image path, ownership
# included, the first time each volume is created. That is what makes a bind-mounted host folder
# unsafe here: a host directory's existing ownership overrides what was set above, and it will
# usually NOT match this non-root user, so SQLite and upload writes fail with a permission error.
# A named volume has no pre-existing host ownership to override it with, so it reliably inherits
# capa:capa from the image instead. See docker-compose.yml and the README's Docker section.
VOLUME ["/app/data", "/app/uploads"]

USER capa

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)" || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
