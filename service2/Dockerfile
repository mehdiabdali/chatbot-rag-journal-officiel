#Le Dockerfile construit l’image Docker du Service 2.
# Il installe les dépendances Python, copie le code source,
# expose le port 8002, puis démarre l’API FastAPI avec Uvicorn.

# Image Python légère utilisée pour exécuter le Service 2.
FROM python:3.11-slim

# Définit le dossier de travail dans le conteneur.
WORKDIR /app

# Copie d'abord le fichier des dépendances pour optimiser le cache Docker.
COPY requirements.txt .

# Installe les bibliothèques Python nécessaires au service.
RUN pip install --no-cache-dir -r requirements.txt

# Copie le code source du Service 2 dans le conteneur.
COPY . .

# Indique que le service écoute sur le port 8002.
EXPOSE 8002

# Lance l'application FastAPI avec Uvicorn.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8002"]
