FROM python:3.12-slim AS dependencies
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
WORKDIR /srv
COPY requirements.lock .
RUN python -m venv /opt/venv && /opt/venv/bin/pip install --only-binary=:all: --require-hashes -r requirements.lock && /opt/venv/bin/pip check
COPY scripts/install_perception.py scripts/perception.json ./scripts/
RUN /opt/venv/bin/python scripts/install_perception.py

FROM python:3.12-slim
WORKDIR /srv
ENV PATH="/opt/venv/bin:$PATH" APP_ENV=production PYTHON_DOTENV_DISABLED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DB_BACKEND=supabase CHECKPOINTER=postgres SECURE_COOKIES=1 REQUIRE_CONTROLLER_LOGIN=1 ENABLE_LEGACY_FLOW=0 REFRESH_DEMO_SCHEDULE=0 ENABLE_FORECAST=0 ENABLE_WEATHER=0
COPY --from=dependencies /opt/venv /opt/venv
COPY --from=dependencies /srv/.cache/perception ./.cache/perception
COPY scripts/check_release.py scripts/perception.json ./scripts/
COPY app ./app
COPY static ./static
COPY LICENSE .
RUN printf "window.SYNCRIA_API_URL = '';\n" > static/config.js
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=10s --start-period=45s --retries=3 CMD ["python","-c","import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health',timeout=8)"]
CMD ["python","-m","uvicorn","app.main:app","--host","0.0.0.0","--port","8000","--no-access-log","--timeout-graceful-shutdown","60"]
