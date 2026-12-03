"""
Service 6 - run.py

Ce fichier permet de lancer le Service 6 directement en local avec Uvicorn.

Commande possible :
python app/run.py

Le service sera lancé sur :
http://localhost:8006

La route principale sera :
POST http://localhost:8006/api/chat

"""

import uvicorn


if __name__ == "__main__":
    # Lancement de l'application FastAPI définie dans app/main.py.
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=8006,
        reload=True,
    )