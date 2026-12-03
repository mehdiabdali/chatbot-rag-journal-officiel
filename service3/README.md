
# Service 3 - Vectorisation

## 1. Rôle du service

Le Service 3 est le microservice de vectorisation du projet RAG Journal Officiel du Sénégal.

Il intervient après le Service 2 de segmentation.

Son rôle est de recevoir des segments textuels, aussi appelés chunks, puis de générer un embedding pour chaque segment.

Un embedding est un vecteur numérique qui représente le sens du texte. Ces vecteurs seront ensuite envoyés au Service 4 pour être indexés dans Qdrant.

---

## 2. Place dans le pipeline RAG

Le pipeline complet est composé de 6 services :

1. Service 1 : consolidation / ingestion depuis PostgreSQL
2. Service 2 : segmentation
3. Service 3 : vectorisation
4. Service 4 : indexation Qdrant
5. Service 5 : recherche / retrieval
6. Service 6 : génération de réponse LLM

Le Service 3 reçoit donc les segments produits par le Service 2 et prépare les données pour le Service 4.

Flux simplifié :

```text
Service 2
  ↓
Segments textuels
  ↓
Service 3 - Vectorisation
  ↓
Segments avec embeddings
  ↓
Service 4 - Indexation Qdrant


## Commandes et liens importants
```
cd service-3-vectorisation
pip install -r requirements.txt
py app/run.py
Invoke-RestMethod http://localhost:8003/
docker compose up --build
docker logs -f jo_service_3_vectorisation
docker compose down
git remote add origin main
git add .
git commit -m "Documentation du service 3 vectorisation"
git branch -M main
git push origin main
git pull origin main

http://localhost:8003
http://localhost:8003/docs
http://localhost:8003/health

```

