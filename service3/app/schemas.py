"""
Schémas Pydantic du Service 3 - Vectorisation.

Ce fichier définit les formats des données échangées avec l'API.

Le Service 3 reçoit des segments textuels produits par le Service 2.
Il renvoie ces mêmes segments enrichis avec un champ embedding.

"""

#schema sert seulement à dire les formats de données attendus par l'API et ceux renvoyés par l'API

from typing import Any, Dict, List
from pydantic import BaseModel, Field


class RequeteVectorisation(BaseModel):
    """
    Format de la requete recu par l'API et donc envoyé au service 3

    Entrée attendue :
    - segments : liste de segments produits par le Service 2.

    Chaque segment est représenté par un dictionnaire JSON.
    On utilise Dict[str, Any] pour conserver toutes les métadonnées
    sans devoir les déclarer une par une.


    """
    segments: List[Dict[str, Any]] = Field(default_factory=list)


class ReponseVectorisation(BaseModel):
    """
    Format de la réponse renvoyée par le Service 3.

    Sortie renvoyée :
    - message : indique si la vectorisation s'est bien déroulée ;
    - nombre_segments : nombre de segments retournés ;
    - segments : liste des segments enrichis avec leurs embeddings.

    """
    message: str
    nombre_segments: int
    segments: List[Dict[str, Any]]
