FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
RUN apt-get update && apt-get install -y --no-install-recommends redis-server ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system madaar && useradd --system --gid madaar --create-home madaar
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY --chown=madaar:madaar . .
RUN install -d -m 0755 -o madaar -g madaar /app/staticfiles
USER madaar
ENV DJANGO_SETTINGS_MODULE=config.settings.render PORT=10000
CMD ["python", "deploy/render_start.py"]
