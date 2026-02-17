FROM python:3.13-slim

WORKDIR /app
COPY pyproject.toml /app/
# If you have a lockfile, copy it too (uv.lock / poetry.lock)
# COPY uv.lock /app/

RUN pip install -U pip && pip install .

COPY . /app

EXPOSE 6123
CMD ["python", "-m", "agent.server"]
