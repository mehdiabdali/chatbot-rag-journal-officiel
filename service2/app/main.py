"""
Point d'entrée FastAPI du Service 2 - Segmentation.

Ce microservice reçoit un document consolidé par le Service 1,
le transmet à la couche applicative, puis renvoie les segments produits.

Routes exposées :
- GET / : vérification simple que l'API est démarrée ;
- GET /health : vérification technique utilisée par Docker ou l'orchestrateur ;
- POST /api/segment : route principale de segmentation.
"""
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

# Permet de lancer le service aussi bien comme package Python que directement en local.
try:
    from .schemas import SegmentationRequest, SegmentationResponse
    from .service import ServiceSegmentation
except ImportError:
    from schemas import SegmentationRequest, SegmentationResponse
    from service import ServiceSegmentation


app = FastAPI(
    title="Service 2 - Segmentation",
    description="API FastAPI du Service 2 de segmentation",
    version="1.0.0",
)

# Autorise les appels HTTP depuis d'autres services ou depuis un frontend.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
# Instance principale utilisée par les routes pour exécuter la segmentation.
service_segmentation = ServiceSegmentation()


@app.get("/")
def accueil():
    """
    Retourne les informations de base sur le service.

    Cette route est utile pour vérifier que le service est bien démarré et accessible.
    """

    return {
        "service": "Service 2 - Segmentation",
        "status": "running",
        "docs": "/docs",
    }


@app.get("/health")
def health_check():
    """
    Vérifie que le service est disponible.
    """

    return {
        "status": "ok",
        "service": "service_2_segmentation",
    }


@app.post("/api/segment", response_model=SegmentationResponse)
def segmenter_document(requete: SegmentationRequest):
    """
    Endpoint principal du Service 2.

    Il reçoit un document et retourne ses segments.

     Entrée :
        SegmentationRequest contenant un champ document.

    Sortie :
        SegmentationResponse avec le nombre de segments et la liste des chunks.
    """

#on accepet deux modes d'import pour permettre le lancement du service depuis le dossier racine ou depuis le dossier service-2
    try:
        resultat = service_segmentation.segmenter(requete.document)
        return resultat

    except Exception as erreur:
        raise HTTPException(
            status_code=500,
            detail=f"Erreur pendant la segmentation : {str(erreur)}",
        )