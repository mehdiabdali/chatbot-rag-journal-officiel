"""
fichier de lancement local du service 3
ce fichier edmarre l'application FastAPI
utilise pour lancer sans passser par docker

"""

import uvicorn

if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=8003,
        reload=True,
    )
