# Service 4 indexation


Ce service correspond au Service 4 du projet RAG Journal Officiel du Sénégal.

Son rôle est d’indexer dans Qdrant les segments déjà vectorisés par le Service 3.

Le Service 4 reçoit des segments contenant déjà un champ embedding, puis il les transforme en points Qdrant avec :
un identifiant ;
un vecteur ;
un payload contenant les métadonnées du document.

Ces données seront ensuite utilisées par le Service 5 pour faire la recherche par similarité.

## Fonctionnement

e service :

reçoit les segments vectorisés ;
vérifie que les embeddings sont valides ;
crée la collection Qdrant si elle n’existe pas ;
prépare les points à indexer ;
ajoute les métadonnées dans le payload ;
envoie les points dans Qdrant avec un upsert.

## Routes API

GET / 
GET /health 
POST /api/index 
GET /api/collection 
POST /api/update-metadata

## fichiers principaux 


app/main.py -> Routes FastAPI 

app/schemas.py -> Modèles d'entrée et de sortie API app/service.py Lien entre l'API et la logique d'indexation 

app/indexation_document.py -> Logique principale Qdrant 

config.py ->  Configuration du service 

run.py ->  Lancement local Dockerfile Construction de l'image Docker 

docker-compose.yml -> Lancement avec Qdrant

## lancer en local 

Installer les dépendances : pip install -r requirements.txt

Lancer le service : python run.py

Le service sera disponible sur : http://localhost:8004


## lancer avce docker compose

Construire et lancer les conteneurs : docker compose up --build

Lancer en arrière-plan : docker compose up --build -d

Voir les logs : docker compose logs -f service-4-indexation

Arrêter les conteneurs : docker compose down
