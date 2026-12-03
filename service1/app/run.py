"""
Point de lancement local du Service 1.

Ce fichier permet de démarrer l'API FastAPI sans Docker.
Il est surtout utile en développement.

En production ou avec Docker Compose, le service est plutôt lancé
par la commande définie dans le Dockerfile.
"""
import uvicorn

if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=8001,
        #le serveur redemarre automatiquement si des modifications sont apportées au code 
        reload=True,
    )
