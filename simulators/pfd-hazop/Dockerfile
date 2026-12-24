FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PFD2EL_SYSTEM_PURPOSE_SHEET=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        libgl1 \
        libglib2.0-0 \
        libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/simulators/pfd-hazop

COPY pfd-hazop/requirements.txt /tmp/hazop-requirements.txt
COPY pfd-el/requirements.txt /tmp/pfd-el-requirements.txt
RUN pip install -r /tmp/hazop-requirements.txt -r /tmp/pfd-el-requirements.txt

COPY pfd-hazop /opt/simulators/pfd-hazop
COPY pfd-el/agent_extract.py /opt/simulators/pfd-el/agent_extract.py
COPY pfd-el/skills /opt/simulators/pfd-el/skills
COPY pfd-el/system_purpose /opt/simulators/pfd-el/system_purpose

RUN mkdir -p /opt/simulators/pfd-hazop/work /opt/simulators/pfd-hazop/outputs \
    && useradd --system --create-home --home-dir /home/app app \
    && chown -R app:app /opt/simulators

USER app

EXPOSE 8000

CMD ["uvicorn", "api:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
