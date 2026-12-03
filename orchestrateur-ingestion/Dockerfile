FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY orchestrateur.py .
COPY main_ingestion_sql.py .
COPY service_http.py .

RUN mkdir -p /app/data

EXPOSE 8010

# Le conteneur tourne en service permanent, exposant /api/ingest pour
# déclencher l'ingestion à la demande (voir service_http.py). Pour un
# lancement manuel ponctuel, le script CLI reste utilisable dans le
# conteneur : docker compose exec jo_orchestrateur python main_ingestion_sql.py
CMD ["uvicorn", "service_http:app", "--host", "0.0.0.0", "--port", "8010"]
