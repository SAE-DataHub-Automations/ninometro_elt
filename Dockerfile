# ETL Niñómetro → datasae. Construir desde esta carpeta:  docker build -t ninometro-etl:latest .
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PROFILE=production TZ=America/Lima

WORKDIR /app
COPY requirements-etl.txt .
RUN pip install --no-cache-dir -r requirements-etl.txt

COPY main.py config.yml ./
COPY ninometro/ ./ninometro/

# DATABASE_URL se inyecta al correr (nunca va en la imagen)
CMD ["python", "main.py"]
