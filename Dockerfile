FROM python:3.13-slim
WORKDIR /app
# zona horaria de Chile: los informes y el respaldo diario usan la fecha local
RUN apt-get update && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/*
ENV TZ=America/Santiago
COPY server/requirements.txt server/requirements.txt
RUN pip install --no-cache-dir -r server/requirements.txt
COPY server server
COPY static static
ENV DB_PATH=/datos/mercadito.db
EXPOSE 8000
CMD ["uvicorn", "server.app:app", "--host", "0.0.0.0", "--port", "8000"]
