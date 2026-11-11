FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /srv/backend
# Docker CLI only (no daemon): used to start sandbox containers on the host daemon.
COPY --from=docker:27-cli /usr/local/bin/docker /usr/local/bin/docker
COPY requirements.lock pyproject.toml ./
RUN pip install -r requirements.lock
COPY alembic.ini ./
COPY migrations ./migrations
COPY app ./app
# The sandbox image definition is read to record declared dependencies with each run.
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
