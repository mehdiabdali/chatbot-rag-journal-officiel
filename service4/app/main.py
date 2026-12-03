"""
Point d'entrée FastAPI du Service 4 : Indexation Qdrant.

Rôle du fichier :
- créer l'application FastAPI ;
- exposer les routes HTTP du service ;
- recevoir les segments vectorisés envoyés par le Service 3 ou par l'orchestrateur ;
- transmettre ces segments à la couche service ;
- retourner une réponse claire après indexation ;
- exposer une route pour vérifier l'état de la collection Qdrant ;
- exposer une route pour mettre à jour uniquement les métadonnées d'un document déjà indexé.

Important :
Ce fichier ne contient pas la logique métier Qdrant.
Il délègue le travail à ServiceIndexation, défini dans service.py.
"""

from fastapi import FastAPI
from app.schemas import (
    RequeteIndexation,
    ReponseIndexation,
    ReponseInformations,
    RequeteMajMetadonnees,
    ReponseMajMetadonnees,
)
from app.service import ServiceIndexation


# creation de l'application FastAPI
#FastAPI permet de creer une API web
app = FastAPI(
    title="Service 4 - Indexation",
    description="Service d'indexation des segments vectorisés dans Qdrant.",
    version="1.0.0",
)

#instance du service
#fait le lien entre les routes API et la logique Qdrant
service_indexation = ServiceIndexation()


@app.get("/")
def accueil():
    """
    route d'accueil
    permet de verfier rapidement que le servcie 4 repond
    """
    return {
        "service": "Service 4 - Indexation",
        "status": "ok",
    }


@app.get("/health")
def health():
    """
    route de santé
    elle utilsie docker
    on verifie que le service a bien demarré
    """
    return {
        "status": "ok",
        "service": "service-4-indexation",
    }


@app.post("/api/index", response_model=ReponseIndexation)
def indexer_segments(requete: RequeteIndexation):
    """
    route principale
    Reçoit des segments vectorisés et les stocke dans Qdrant.

    role : 
    -recupere les segments envoyés dans la requete 
    -les transmet au service_indexation 
    -service_indexaction appelle ensuite l'indexaction
    -indexaction prepare les points Qdrant 
    """
    return service_indexation.indexer(requete.segments)


@app.get("/api/collection", response_model=ReponseInformations)
def informations_collection():
    """
    route qui donne des informations sur la collection Qdrant.
    elle permet de savoir :
    -si la collection existe 
    -le nom de la collection 
    -le nb de points stockes
    -la dimension des veteurs
    """
    return service_indexation.informations()

@app.post("/api/update-metadata", response_model=ReponseMajMetadonnees)
def maj_metadonnees(requete: RequeteMajMetadonnees):
    """
    route de mise à jour des métadonnées d'un document déjà indexé 
    sans recalculer les embeddings
    sans modifier les vecteurs
    elle mets seulement à jour le payload Qdrabnt
    """
    return service_indexation.mettre_a_jour_metadonnees(
        requete.document_id, requete.metadonnees
    )
