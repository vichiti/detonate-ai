# Sandbox browser: Playwright Chromium, run as non-root (pwuser).
# Read-only filesystem, dropped capabilities and limits are set in docker-compose.yml.
FROM mcr.microsoft.com/playwright/python:v1.65.3-noble AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --break-system-packages -r requirements.txt

COPY netguard.py egress_proxy.py detonate.py forms.js refs.js browse.py service.py ./

USER pwuser
EXPOSE 9000
CMD ["python3", "service.py"]

# Test image: same as runtime plus pytest and the tests.
FROM runtime AS test
USER root
COPY requirements-dev.txt pytest.ini ./
RUN pip install --no-cache-dir --break-system-packages -r requirements-dev.txt
COPY tests ./tests
USER pwuser
CMD ["python3", "-m", "pytest", "-p", "no:cacheprovider"]
