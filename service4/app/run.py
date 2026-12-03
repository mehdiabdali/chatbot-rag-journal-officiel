"""
Script de lancement local du Service 4 : Indexation Qdrant.

Rôle du fichier :
- démarrer l'API FastAPI du Service 4 ;
- lancer le serveur Uvicorn ;
- rendre le service accessible sur le port 8004.

Ce fichier est utile quand on veut lancer le service directement en local,
sans forcément passer par Docker.

Commande  :
    python run.py

Après lancement, le service est accessible ici :
    http://localhost:8004

Routes utiles :
    GET  http://localhost:8004/
    GET  http://localhost:8004/health
    POST http://localhost:8004/api/index
    GET  http://localhost:8004/api/collection
    POST http://localhost:8004/api/update-metadata

Si Qdrant n'est pas lancé, les routes liées à la collection ou à l'indexation
peuvent provoquer une erreur de connexion.
"""

import uvicorn

if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=8004,
        reload=True,
    )
