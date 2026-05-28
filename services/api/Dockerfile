FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

# B3.c Phase 3a — install Chromium for Playwright-based subscriber-cookie
# body extraction (worker process group only invokes this at runtime;
# app + scheduler carry the unused binary at rest, ~250 MB image bloat).
# `--with-deps` apt-gets the system libraries Chromium needs (libnss3,
# libatk, libcups2, etc.) so we don't have to track them by hand.
# Skip if PLAYWRIGHT_SKIP_CHROMIUM=1 is set as a Docker build arg (for
# faster local rebuilds when not touching the browser path).
ARG PLAYWRIGHT_SKIP_CHROMIUM=0
RUN if [ "$PLAYWRIGHT_SKIP_CHROMIUM" != "1" ]; then \
        playwright install --with-deps chromium; \
    else \
        echo "PLAYWRIGHT_SKIP_CHROMIUM=1 — skipping Chromium install"; \
    fi

COPY . /app

EXPOSE 8080

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080", "--workers", "2"]

