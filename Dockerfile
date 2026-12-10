# Scanner API. Build context is the repository root.
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY scanner/requirements.txt scanner/requirements.txt
RUN pip install --no-cache-dir -r scanner/requirements.txt
COPY scanner scanner
RUN useradd --create-home app && mkdir -p data && chown app data
USER app
EXPOSE 8010
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8010/api/health', timeout=4)"
# One worker: the scan engine and its WebSocket clients live in this process.
CMD ["uvicorn", "scanner.api:app", "--host", "0.0.0.0", "--port", "8010", "--workers", "1"]
