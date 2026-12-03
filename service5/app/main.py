from contextlib import asynccontextmanager

from fastapi import FastAPI
from app.schemas import RequeteRecherche, ReponseRecherche, ReponseFiltresDisponibles
from app.service import ServiceRecherche

"""
creation d"une seule instance 

ServiceRecherche contient lui-même le moteur RechercheDocument,
qui s'occupe de :
- vectoriser la question utilisateur ;
- interroger Qdrant ;
- récupérer les segments les plus proches ;
- appliquer les filtres et le score minimum.

"""
service_recherche = ServiceRecherche()


@asynccontextmanager
async def cycle_de_vie(app: FastAPI):
    """
    Fonction exécutée au démarrage et à l'arrêt de l'application FastAPI.

    Ici, on l'utilise pour charger le modèle d'embedding dès le démarrage
    du conteneur.
    """
    service_recherche.moteur_recherche.charger_modele_si_necessaire()
    yield


#creation de l'application FastAPI
# Elle reçoit des requêtes HTTP et renvoie des réponses JSON.
app = FastAPI(
    title="Service 5 - Recherche",
    description="Service de recherche sémantique dans Qdrant pour le RAG Journal Officiel.",
    version="1.0.0",
    lifespan=cycle_de_vie,
)


@app.get("/")
def accueil():
    return {
        "service": "Service 5 - Recherche",
        "status": "ok",
    }


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "service-5-recherche",
    }


@app.post("/api/search", response_model=ReponseRecherche)
def rechercher(requete: RequeteRecherche):
    """
    route principale

    Entrée :
    - question : question posée par l'utilisateur ;
    - top_k : nombre maximum de résultats à retourner ;
    - filtres : filtres optionnels sur les métadonnées Qdrant.

    Traitement :
    - la question est envoyée à ServiceRecherche ;
    - ServiceRecherche appelle le moteur RechercheDocument ;
    - RechercheDocument vectorise la question ;
    - RechercheDocument interroge Qdrant ;
    - les meilleurs segments sont renvoyés.

    Sortie :
    - message ;
    - question ;
    - nombre_resultats ;
    - liste des résultats avec texte, score et métadonnées.
    """
    return service_recherche.rechercher(
        question=requete.question,
        top_k=requete.top_k,
        filtres=requete.filtres,
        mots_cles_expansion=requete.mots_cles_expansion,
    )


@app.get("/api/filtres", response_model=ReponseFiltresDisponibles)
def filtres_disponibles():
    """
    Renvoie les valeurs réellement présentes dans Qdrant pour les champs
    filtrables (type_acte, numero_jo), pour alimenter un menu déroulant
    côté front/widget plutôt qu'un champ texte libre.
    """
    return service_recherche.obtenir_filtres_disponibles()


@app.get("/api/documents/existe")
def document_existe(chemin_minio: str):
    """
    Vérifie qu'un chemin_minio correspond à un document réellement indexé.

    Utilisé par la gateway avant de servir un PDF depuis MinIO
    (GET /api/documents/{chemin_objet}), pour ne jamais transmettre à
    MinIO un chemin fourni tel quel par le client sans l'avoir validé
    contre le corpus indexé.
    """
    return {"existe": service_recherche.chemin_minio_existe(chemin_minio)}
