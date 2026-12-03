"""
Service 1 - API de consolidation.

Ce fichier expose les routes FastAPI du Service 1.

Le Service 1 reçoit une demande de consolidation, lit les documents depuis
PostgreSQL via la couche ServiceConsolidation, puis renvoie des documents
normalisés prêts pour les services suivants du pipeline RAG.

Ce fichier ne contient pas la logique SQL directement :
- les requêtes SQL sont définies dans pipeline/mapping_sql.py ;
- la lecture et la transformation sont faites dans app/consolidation_document.py ;
- l'organisation de la réponse est faite dans app/service.py.
"""


from typing import Optional

from fastapi import FastAPI, HTTPException
from app.schemas import RequeteConsolidation, ReponseConsolidation, ReponseComptage
from app.service import ServiceConsolidation


# on cree l'application FastAPI et on lui donne un titre, une description et une version
#c'est le point d'entrée de l'application, c'est ici que l'on va définir les routes et les endpoints
app = FastAPI(
    title="Service 1 - Consolidation",
    description="Service de consolidation des données SQL du RAG Journal Officiel.",
    version="1.0.0",
)

# on cree une seule instance de ServiceConsolidation pour toute l'application, pour éviter de recréer l'objet à chaque requête
service_consolidation = ServiceConsolidation()

"""
Les routes FastAPI sont définies ici, elles font le lien entre les requêtes HTTP et la logique de consolidation SQL.
Elles appellents serviceconsolidatoi qui appelle consolidationdoncument

"""

# Les routes :

@app.get("/")
def accueil():
    return {
        "service": "Service 1 - Consolidation",
        "status": "ok",
    }


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "service-1-consolidation",
    }


@app.post("/api/consolidate", response_model=ReponseConsolidation)
def consolider(requete: RequeteConsolidation):
    """
    Lit un lot depuis PostgreSQL et retourne des documents consolidés.
    """
    try:
        return service_consolidation.consolider_lot(
            type_document=requete.type_document,
            dernier_id=requete.dernier_id,
        )
    except ValueError as erreur:
        # dernier_id fourni avec un type_document ambigu (voir
        # ServiceConsolidation.consolider_lot) : erreur d'usage de l'API,
        # pas une panne — 422 plutôt qu'un 500 brut.
        raise HTTPException(status_code=422, detail=str(erreur))


@app.get("/api/count", response_model=ReponseComptage)
def compter(type_document: Optional[str] = None):
    """
    Renvoie le nombre réel de documents disponibles en base pour un type de
    document (avec id min/max), indépendamment de tout checkpoint.

    Sert de vérité de référence à l'orchestrateur d'ingestion pour détecter
    un trou de couverture (voir OrchestrateurIngestion.ingerer_source).
    """
    return service_consolidation.compter(type_document=type_document)


@app.post("/api/sync", response_model=ReponseConsolidation)
def synchroniser(requete: RequeteConsolidation):
    """
    Alias de /api/consolidate.

    On garde /api/sync car c'est le nom prévu dans le cahier des charges.
    Délègue à consolider() (plutôt que dupliquer son corps) pour ne plus
    risquer de diverger, comme c'était arrivé quand le garde-fou 422 sur
    dernier_id avait été ajouté à consolider() sans être répercuté ici.
    """
    return consolider(requete)
