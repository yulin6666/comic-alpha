ARG PYTHON_IMAGE=python:3.12-slim
FROM $PYTHON_IMAGE
ARG UV_VERSION=0.10.8
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 UV_LINK_MODE=copy
WORKDIR /app
RUN pip install --no-cache-dir uv==$UV_VERSION
COPY backend/pyproject.toml backend/uv.lock /app/backend/
RUN uv sync --project backend --frozen --no-dev --group cloud --no-install-project
COPY backend/ /app/backend/
COPY frontend/ /app/frontend/
COPY index.html /app/index.html
COPY assets/brand/comicperfect-logo.png /app/assets/brand/comicperfect-logo.png
COPY ComicBrain/.agents/skills/ /app/ComicBrain/.agents/skills/
COPY ComicBrain/AGENTS.md /app/ComicBrain/AGENTS.md
RUN groupadd --gid 10001 comic && useradd --uid 10001 --gid comic --create-home comic
ENV PATH="/app/backend/.venv/bin:$PATH" APP_MODE=cloud
USER 10001:10001
WORKDIR /app/backend
CMD ["gunicorn", "--config", "gunicorn.conf.py", "wsgi:app"]
