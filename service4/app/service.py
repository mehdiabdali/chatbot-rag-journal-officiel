
"""
Couche service du Service 4 : Indexation Qdrant.

Rôle du fichier :
- recevoir les données venant des routes FastAPI définies dans main.py ;
- convertir les segments JSON en objets Python simples ;
- appeler la classe IndexationDocument qui contient la logique Qdrant ;
- retourner des réponses simples à l'API.

Important :
Ce fichier ne communique pas directement avec Qdrant.
Il délègue cette responsabilité à IndexationDocument.



"""

from types import SimpleNamespace
from typing import Any, Dict, List

try:
    #import utilisé quand le projet est lance comme package avec 
    #uvicorn app.main:app
    from .indexation_document import IndexationDocument
except ImportError:
    #import de secours si le fichier est lancé direrectement
    from indexation_document import IndexationDocument


class ServiceIndexation:
    """
    Service applicatif du Service 4.

    cette classe fait l'intermediare entre : 
    -l'API FastAPI
    -la classe IndexactionDocument
    -Qdrant

    elle recoit des segmenst deja vectorisés par le service 3
    le role de cette classe est de preparer les données des segments avant de les transmettre à IndexactionDocument
    """

    def __init__(self):
        """
        Initialise le service d'indexation
        """
        self.indexeur = IndexationDocument()

    def _dict_vers_objet(self, donnees: Dict[str, Any]):
        """
        Transforme un segment JSON ( un dico ) en objet Python.
        Cela permet de réutiliser ton code existant.
        """
        return SimpleNamespace(**donnees)

    def indexer(self, segments_json: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        indexe une liste de segments recu depuis l'API 
        cette methode est appelée par la route POST /api/index
        """
        if segments_json is None or len(segments_json) == 0:
            return {
                "message": "Aucun segment à indexer.",
                "nombre_segments_indexés": 0,
            }
        
        #conversion des dico JSON en objets python simples
        #cela permet à IndexationDocument de lire les champs avec getattr()
        segments = [
            self._dict_vers_objet(segment_json)
            for segment_json in segments_json
        ]

        #appel de la vraie logique d'indexation Qdrant
        nombre_indexe = self.indexeur.indexer_segments(segments)

        return {
            "message": "Indexation terminée avec succès.",
            "nombre_segments_indexés": nombre_indexe,
        }

    def informations(self) -> Dict[str, Any]:
        """
        Retourne les informations de la collection Qdrant.
        cette methode est appele par la route :
        GET /api/collection

        elle permet de savoir : 
        -si la collection existe 
        -le nom de la collection 
        -le nombre de points stockés
        -la dimension des vecteurs
        """
        return self.indexeur.informations_collection()

    def mettre_a_jour_metadonnees(self, document_id: str,metadonnees: Dict[str, Any]) -> Dict[str, Any]:
        """
        met à jour uniuement les metadonnes d'un document deja indexé
        methode appele par la route : POST /api/update-data
        elle met à jour le payload  Qdrant 

        et delegue ensuite à IndexationDocument.mettre_a_jour_payload :
        fusionne les métadonnées dans le payload existant, vecteur inchangé.
        """
        n = self.indexeur.mettre_a_jour_payload(document_id, metadonnees)
        return {"document_id": document_id, "mis_a_jour": n}
