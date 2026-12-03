"""
Point d'entrée FastAPI de la gateway du RAG Journal Officiel.

Ce fichier contient uniquement :
- la création de l'application FastAPI ;
- la configuration CORS ;
- le cycle de vie des clients HTTP ;
- les routes HTTP de la gateway.

La logique d'orchestration du chat se trouve dans orchestrateur_chat.py.
La gestion des PDF MinIO se trouve dans gestion_pdf_minio.py.
"""

from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware

try:
    from .configuration_gateway import (
        CORS_ORIGINS,
        URL_ORCHESTRATEUR,
    )
    from .gestion_pdf_minio import ServiceDocuments
    from .orchestrateur_chat import ServiceGateway
    from .schemas_gateway import (
        ReponseGatewayChat,
        RequeteChat,
    )

except ImportError:
    from configuration_gateway import (
        CORS_ORIGINS,
        URL_ORCHESTRATEUR,
    )
    from gestion_pdf_minio import ServiceDocuments
    from orchestrateur_chat import ServiceGateway
    from schemas_gateway import (
        ReponseGatewayChat,
        RequeteChat,
    )


# Services utilisés par les routes de la gateway.
service_gateway = ServiceGateway()
service_documents = ServiceDocuments()


@asynccontextmanager
async def cycle_de_vie(application: FastAPI):
    """
    Ouvre le client HTTP partagé au démarrage de la gateway,
    puis le ferme lors de son arrêt.
    """
    await service_gateway.ouvrir()

    try:
        yield
    finally:
        await service_gateway.fermer()


application = FastAPI(
    title="Gateway RAG Journal Officiel",
    lifespan=cycle_de_vie,
)


# Autorise le frontend et le widget à appeler la gateway.
application.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=[
        "Content-Length",
        "Content-Range",
        "Accept-Ranges",
        "Content-Disposition",
    ],
)


@application.get("/api/health")
async def health():
    """
    Vérifie que la gateway fonctionne.
    """
    return {
        "statut": "ok",
    }


@application.post("/api/ingest")
async def declencher_ingestion():
    """
    Déclenche une nouvelle ingestion auprès de l'orchestrateur.

    L'orchestrateur lance le traitement en arrière-plan.
    Cette route ne reste donc pas bloquée pendant toute l'ingestion.
    """
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            reponse = await client.post(
                f"{URL_ORCHESTRATEUR}/api/ingest"
            )

            reponse.raise_for_status()

            return reponse.json()

    except httpx.HTTPError as erreur:
        raise HTTPException(
            status_code=502,
            detail=(
                "Erreur lors de l'appel à l'orchestrateur : "
                f"{erreur}"
            ),
        ) from erreur


@application.get("/api/ingest/status")
async def statut_ingestion():
    """
    Récupère l'état de la dernière ingestion déclenchée.
    """
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            reponse = await client.get(
                f"{URL_ORCHESTRATEUR}/api/ingest/status"
            )

            reponse.raise_for_status()

            return reponse.json()

    except httpx.HTTPError as erreur:
        raise HTTPException(
            status_code=502,
            detail=(
                "Erreur lors de l'appel à l'orchestrateur : "
                f"{erreur}"
            ),
        ) from erreur


@application.get("/api/filtres")
async def filtres_disponibles():
    """
    Récupère les filtres disponibles depuis le Service 5.
    """
    try:
        return await service_gateway.obtenir_filtres_disponibles()

    except httpx.HTTPError as erreur:
        raise HTTPException(
            status_code=502,
            detail=(
                "Erreur lors de l'appel au Service 5 : "
                f"{erreur}"
            ),
        ) from erreur


@application.post(
    "/api/chat",
    response_model=ReponseGatewayChat,
)
async def generer_reponse(
    requete: RequeteChat,
):
    """
    Corrige la question, recherche les passages pertinents
    et génère la réponse finale.
    """
    try:
        return await service_gateway.traiter_chat(
            requete
        )

    except httpx.HTTPError as erreur:
        raise HTTPException(
            status_code=502,
            detail=(
                "Erreur lors de l'appel à un service : "
                f"{erreur}"
            ),
        ) from erreur


@application.get("/api/documents/{chemin_objet:path}")
async def servir_pdf(
    chemin_objet: str,
    request: Request,
):
    """
    Vérifie que le document appartient au corpus indexé,
    puis sert le PDF depuis MinIO.
    """
    try:
        existe = await service_gateway.document_existe(
            chemin_objet
        )

    except httpx.HTTPError as erreur:
        raise HTTPException(
            status_code=502,
            detail=(
                "Impossible de vérifier le document "
                "auprès du Service 5 : "
                f"{erreur}"
            ),
        ) from erreur

    if not existe:
        raise HTTPException(
            status_code=404,
            detail="PDF non disponible pour ce document.",
        )

    return await run_in_threadpool(
        service_documents.servir_pdf,
        chemin_objet,
        request.headers.get("range"),
    )