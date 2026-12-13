FROM python:3.12-slim
WORKDIR /app
COPY build.py /app/
ENV PYTHONUNBUFFERED=1 DATA_DIR=/data SMART_PORT=8000
CMD ["python3", "/app/build.py"]
