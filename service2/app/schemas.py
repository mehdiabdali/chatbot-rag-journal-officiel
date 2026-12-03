"""
Schémas d'entrée et de sortie du Service 2 - Segmentation.

Ce fichier définit les modèles Pydantic utilisés par FastAPI pour :
- valider les données reçues par l'API ;
- documenter automatiquement les routes dans /docs ;
- structurer les réponses renvoyées au client ou aux autres services.

Le Service 2 reçoit un document consolidé par le Service 1
et renvoie une liste de segments prêts à être envoyés au Service 3.
"""

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class SegmentationRequest(BaseModel):
    """
    Modele de requete pour la route POST /api/segment du Service 2

    On reçoit un document au format JSON.
    Ce document vient du Service 1.

    le champ document contient le document consolidé à segmenter.
    il est flexible afin d'accepter différents formats de documents venant du Service 1 ou de postgreSQL

    """

    document: Dict[str, Any] = Field(
        ...,
        description="Document à segmenter"
    )


class SegmentationResponse(BaseModel):
    """
    Modèle de reponse renvoyé apres la segmentation 
    La reponse indique si le traitement s'est terminbé correctement
    identifie le document traité et fournit la liste des segments générés.

    Les segments produits seront ensuite utilisés par le Service 3
    pour calculer les embeddings.
    """

    message: str
    document_id: Optional[str]
    nombre_segments: int
    segments: List[Dict[str, Any]]