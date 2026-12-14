FROM python:3.12-slim
WORKDIR /app
COPY monitor.py /app/monitor.py
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
CMD ["python", "/app/monitor.py"]
