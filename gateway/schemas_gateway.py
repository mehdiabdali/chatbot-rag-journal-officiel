"""
SchÃ©mas Pydantic de la gateway.

Ils dÃ©crivent les donnÃ©es reÃ§ues depuis le frontend et la rÃ©ponse renvoyÃ©e
par la route /api/chat.
"""

from typing import Dict, List, Optional

from pydantic import BaseModel, Field, field_validator


class RequeteChat(BaseModel):
    """RequÃªte envoyÃ©e par le frontend Ã  POST /api/chat."""

    question: str
    type_acte: Optional[str] = None
    numero_jo: Optional[str] = None
    service_emetteur: Optional[str] = None
    type_document: Optional[str] = None
    historique: Optional[List[Dict[str, str]]] = None

    @field_validator("question")
    @classmethod
    def question_non_vide(cls, valeur):
        if valeur is None or valeur.strip() == "":
            raise ValueError("La question ne peut pas Ãªtre vide.")

        return valeur.strip()


class SourceChat(BaseModel):
    """Source affichÃ©e sous la rÃ©ponse du chatbot."""

    id_document: str
    titre_document: str
    type_acte: Optional[str] = None
    numero_jo: Optional[str] = None
    date_publication: Optional[str] = None
    service_emetteur: Optional[str] = None
    page: int = 1
    extrait: str = ""


class ReponseGatewayChat(BaseModel):
    """RÃ©ponse finale attendue par le frontend."""

    texte: str
    sources: List[SourceChat] = Field(default_factory=list)
    question_corrigee: Optional[str] = None

