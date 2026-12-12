FROM ghcr.io/astral-sh/uv:0.13.12-python3.11-trixie-slim
ENV PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy \
    PANELPLAY_MODE=hosted PANELPLAY_DATA_DIR=/data PORT=8080
WORKDIR /app/player
COPY player/pyproject.toml player/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY player/backend ./backend
COPY player/static ./static
COPY player/gunicorn.conf.py ./
EXPOSE 8080
CMD [".venv/bin/gunicorn", "--config", "gunicorn.conf.py", "wsgi:application"]
