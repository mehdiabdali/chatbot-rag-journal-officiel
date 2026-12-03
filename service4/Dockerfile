
# Image Python utilisée pour construire le conteneur.
FROM python:3.11-slim

# Dossier de travail dans le conteneur.
WORKDIR /app

# Copie du fichier requirements.txt dans le conteneur.
COPY requirements.txt .

# Installation des dépendances Python.
# --no-cache-dir évite de garder le cache pip dans l'image Docker.
RUN pip install --no-cache-dir -r requirements.txt

# Copie de tout le code du projet dans le conteneur.
COPY . .

# Port utilisé par le Service 4.
EXPOSE 8004

# Commande lancée au démarrage du conteneur.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8004"]
