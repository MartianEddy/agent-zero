FROM python:3.12-slim

# PYTHONPATH: child processes (the C2PA check runs in a spawned process) must find the `app`
# package even when the parent was started by the `celery` launcher.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && \
    rm -rf /var/lib/apt/lists/*
RUN groupadd --system --gid 10001 agentzero && \
    useradd --system --uid 10001 --gid agentzero --create-home agentzero
COPY pyproject.toml poetry.lock ./
RUN pip install --no-cache-dir poetry==2.5.1 && \
    poetry config virtualenvs.create false && \
    poetry install --only main --no-root
# Optional OCR for scanned PDFs: docker build --build-arg WITH_OCR=true
# opencv-python (a rapidocr dependency) needs libGL, which slim lacks; use the headless build.
ARG WITH_OCR=false
RUN if [ "$WITH_OCR" = "true" ]; then \
      poetry install --only main --no-root --extras ocr && \
      pip uninstall -y opencv-python && \
      pip install --no-cache-dir --force-reinstall --no-deps opencv-python-headless; \
    fi
COPY --chown=agentzero:agentzero app ./app
COPY --chown=agentzero:agentzero migrations ./migrations
COPY --chown=agentzero:agentzero alembic.ini ./alembic.ini
USER agentzero

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
