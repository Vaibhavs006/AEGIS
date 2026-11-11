FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MPLCONFIGDIR=/tmp
COPY requirements.txt /opt/requirements.txt
RUN pip install --no-cache-dir -r /opt/requirements.txt && pip freeze > /opt/installed.txt
# Experiments run as an unprivileged user with a read-only root filesystem.
USER 65534:65534
WORKDIR /work
ENTRYPOINT ["python", "-I"]
