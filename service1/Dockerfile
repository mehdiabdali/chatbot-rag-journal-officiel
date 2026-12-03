

#commande utile
#lancer : 
#docker compose up --build

#Pour lancer en arrière-plan :
#docker compose up -d --build

#Pour voir les logs :
#docker compose logs -f service-1-consolidation

#Pour arrêter :
#docker compose down

#http://localhost:8001/health



#image python ppur executer le service FastAPI
FROM python:3.11-slim

#dossier de travail à l'interieur du conteneur 
WORKDIR /app

#copie du fichier des dependances python
COPY requirements.txt .


#installation des dependances 
RUN pip install --no-cache-dir -r requirements.txt

# copie du code source du service dans le conteneur
COPY . .

# le servbice 1 ecoute sur le port 8001
EXPOSE 8001

#commande la,cée au démarrage du conteneur 
# app.main:app signifie :
# - app/main.py : fichier Python contenant l'application FastAPI
# - app : variable FastAPI créée dans ce fichier
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001"]
