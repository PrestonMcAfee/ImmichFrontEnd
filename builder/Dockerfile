FROM python:3.12-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends tzdata && rm -rf /var/lib/apt/lists/*
COPY build.py /app/
ENV TZ=UTC PYTHONUNBUFFERED=1 DATA_DIR=/data SMART_PORT=8000
CMD ["python3", "/app/build.py"]
