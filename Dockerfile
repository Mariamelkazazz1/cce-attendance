FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN mkdir -p /app/data
ENV CCE_HOST=0.0.0.0 CCE_PORT=8080 CCE_DB_PATH=/app/data/cce.db CCE_MODEL_DIR=/app/models
EXPOSE 8080
# One process, many threads: live notifications use an in-process hub. Put a TLS reverse proxy in front.
CMD ["python", "run.py"]
