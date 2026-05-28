FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

# B3.c Phase 3a — install Google Chrome (NOT Playwright's bundled Chromium)
# for Playwright `channel="chrome"` body extraction. Bundled Chromium gets
# rejected by PerimeterX (Dow Jones) + Akamai (Bloomberg) at the TLS
# fingerprint level even with full stealth patches; real Chrome's JA3
# hash matches normal users. Verified 2026-05-29 against a logged-in WSJ
# subscriber session: bundled Chromium returned 1,552-byte stub, real
# Chrome returned 870 KB authenticated article.
#
# Install steps:
#   1. apt deps for the Chrome installer (wget, gnupg, ca-certs)
#   2. Add Google's apt source + signing key
#   3. Install google-chrome-stable
#   4. Install Playwright system deps (used to control the Chrome process)
#      without downloading the bundled Chromium browser binary
#
# Worker process group invokes Chrome at runtime; app + scheduler carry
# the binary at rest (~150 MB image bloat). Skip via build arg for fast
# local rebuilds when not touching the browser path.
ARG PLAYWRIGHT_SKIP_CHROMIUM=0
RUN if [ "$PLAYWRIGHT_SKIP_CHROMIUM" != "1" ]; then \
        apt-get update && apt-get install -y --no-install-recommends \
            wget gnupg ca-certificates \
        && wget -q -O - https://dl.google.com/linux/linux_signing_key.pub | gpg --dearmor -o /usr/share/keyrings/google-chrome.gpg \
        && echo "deb [arch=amd64 signed-by=/usr/share/keyrings/google-chrome.gpg] http://dl.google.com/linux/chrome/deb/ stable main" > /etc/apt/sources.list.d/google-chrome.list \
        && apt-get update && apt-get install -y --no-install-recommends \
            google-chrome-stable \
        && rm -rf /var/lib/apt/lists/* \
        && playwright install-deps chromium; \
    else \
        echo "PLAYWRIGHT_SKIP_CHROMIUM=1 — skipping Chrome install"; \
    fi

COPY . /app

EXPOSE 8080

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080", "--workers", "2"]

