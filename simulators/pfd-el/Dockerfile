FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        libgl1 \
        libglib2.0-0 \
        libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

# System Purpose pipeline (Steps 1–13) — kept beside the skill for Excel append
ENV PFD2EL_SYSTEM_PURPOSE_SHEET=1

RUN mkdir -p /app/work /app/outputs \
    && useradd --system --create-home --home-dir /home/app app \
    && chown -R app:app /app

USER app

EXPOSE 8000

# 2 workers so /health stays up while one worker runs a long generate.
CMD ["uvicorn", "api:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
