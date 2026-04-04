FROM python:3.13-slim

WORKDIR /app

# Install runtime deps (matches your pyproject deps)
RUN pip install -U pip \
 && pip install \
    "fastapi>=0.110" \
    "uvicorn[standard]>=0.27" \
    "httpx>=0.27" \
    "pydantic>=2.6" \
    "typer>=0.12" \
    "rich>=13.7"

# Copy your code
COPY agent/ /app/agent/
COPY cli/ /app/cli/
COPY configs/ /app/configs/

# Make imports work without installing as a package
ENV PYTHONPATH=/app

EXPOSE 6123
CMD ["python", "-m", "agent.server"]
