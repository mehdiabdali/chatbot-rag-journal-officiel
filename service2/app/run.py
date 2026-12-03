
"""
Script de lancement local du Service 2 - Segmentation.

Ce fichier permet de démarrer l'API FastAPI sans passer directement
par une commande uvicorn dans le terminal.

Le service sera disponible à l'adresse :
http://localhost:8002
"""
#commande pour lancer 

# py app/run.py


import uvicorn

if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=8002,
        reload=True,
    )
