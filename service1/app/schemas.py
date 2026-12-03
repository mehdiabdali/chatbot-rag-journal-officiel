#ce fichier sert à importer un format propre entre l’orchestrateur et le Service 1

from typing import Any, Dict, List, Optional
from pydantic import BaseModel


class RequeteConsolidation(BaseModel):
    """
    Requête envoyée au Service 1.

    type_document :
    - 'texte normatif'
    - 'annonce'
    - vide/null pour lire toutes les sources

    dernier_id :
    - permet de reprendre la lecture après un id SQL précis
    """
    type_document: Optional[str] = None
    dernier_id: Optional[int] = None


class ReponseConsolidation(BaseModel):
    """
    Réponse renvoyée par le Service 1.
    """
    message: str
    nombre_documents: int
    documents: List[Dict[str, Any]]


class ReponseComptage(BaseModel):
    """
    Réponse renvoyée par /api/count.

    Vérité de référence (COUNT/MIN/MAX réels en base) pour que
    l'orchestrateur d'ingestion puisse détecter un trou de couverture,
    plutôt que de faire confiance uniquement au fichier de checkpoint.
    """
    type_document: Optional[str] = None
    total: int
    id_min: Optional[int] = None
    id_max: Optional[int] = None
