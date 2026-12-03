"""
Service 3 - Vectorisation

Ce fichier est le point d'entrée FastAPI du microservice.

Rôle du service :
- recevoir les segments textuels produits par le Service 2 ;
- appeler la logique de vectorisation ;
- renvoyer les segments enrichis avec un embedding ;
- préparer les données pour le Service 4, qui les indexera dans Qdrant.

"""

from fastapi import FastAPI
from app.schemas import RequeteVectorisation, ReponseVectorisation
from app.service import ServiceVectorisation

#creation de l'application FastAPI
app = FastAPI(
    title="Service 3 - Vectorisation",
    description="Service de vectorisation des segments du RAG Journal Officiel.",
    version="1.0.0",
)

#instance principale 
#elle est crée une seuel foisua demarrage du service et est réutilisée pour chaque requête
service_vectorisation = ServiceVectorisation()


@app.get("/")
def accueil():
    """
    route d'accueil du service 
    elle permet de verifier que le service est bien démarré 
    """
    return {
        "service": "Service 3 - Vectorisation",
        "status": "ok",
    }


@app.get("/health")
def health():
    """
    route de santé du service
 Elle peut être utilisée par Docker, par l'orchestrateur,
    ou pendant les tests pour vérifier que le service répond.    """
    return {
        "status": "ok",
        "service": "service-3-vectorisation",
    }


@app.post("/api/vectorize", response_model=ReponseVectorisation)
def vectoriser_segments(requete: RequeteVectorisation):
    """
    Route principale du Service 3.

    Entrée :
    - une liste de segments venant du Service 2.

    Traitement :
    - chaque segment est envoyé au service de vectorisation ;
    - un embedding est généré à partir du texte du segment ;
    - l'embedding est ajouté dans le champ segment.embedding.

    Sortie :
    - la liste des segments enrichis avec leurs embeddings.

    """
    return service_vectorisation.vectoriser(requete.segments)
