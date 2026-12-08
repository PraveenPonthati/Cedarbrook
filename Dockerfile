# One container runs everything (web app + voice agent) via run.py, so it deploys to any container host
# (Render, Railway, Fly.io, a VM). Keys come from the host's environment variables; nothing is baked in.
FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    CEDARBROOK_NO_VENV=1 HOST=0.0.0.0 PORT=8000 DATABASE_PATH=/data/cedarbrook.db
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend backend
COPY agent agent
COPY frontend frontend
COPY tests tests
COPY docs docs
COPY run.py .
# Silero VAD + turn-detector weights at build time, so containers start fast
RUN python run.py download
RUN mkdir -p /data
EXPOSE 8000
CMD ["python", "run.py"]
