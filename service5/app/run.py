import uvicorn

if __name__ == "__main__":
    # reload=True retiré : ce fichier n'est pas le point d'entrée réel (le
    # Dockerfile lance uvicorn directement), mais reload=True est un piège
    # de config dev à ne pas laisser traîner si ça change un jour.
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=8005,
    )
