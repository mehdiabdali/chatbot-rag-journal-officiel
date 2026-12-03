
from types import SimpleNamespace
from typing import Any, Dict, List

try:
    from .vectorisation_document import VectorisationDocument
except ImportError:
    from vectorisation_document import VectorisationDocument


class ServiceVectorisation:
    """
    Service applicatif du Service 3.

    Cette classe fait le lien entre l'API FastAPI et la classe
    qui réalise réellement la vectorisation.

    Rôle :
    - recevoir les segments au format JSON ;
    - convertir les dictionnaires JSON en objets Python simples ;
    - appeler le vectoriseur pour générer les embeddings ;
    - reconvertir les objets en dictionnaires JSON ;
    - renvoyer une réponse structurée à l'API.

    """

    def __init__(self):
        """
        Initialise le service de vectorisation.

        Le vectoriseur est créé une seule fois au démarrage.
        Cela permet de charger le modèle d'embedding une seule fois,
        au lieu de le recharger à chaque appel API.

        """
        # Le modèle d'embedding est chargé une seule fois au démarrage.
        self.vectoriseur = VectorisationDocument()

    def _dict_vers_objet(self, donnees: Dict[str, Any]):
        """
        Transforme un dictionnaire JSON en objet Python.

        Exemple :
        { "texte": "Bonjour" }
        devient :
        objet.texte = "Bonjour"

        Cette conversion facilite l'utilisation des segments dans
        la classe VectorisationDocument, qui manipule des attributs.

        """
        return SimpleNamespace(**donnees)

    def _objet_vers_dict(self, objet) -> Dict[str, Any]:
        """
        Transforme un objet Python en dictionnaire JSON.
        
        Cette conversion est nécessaire avant de renvoyer la réponse
        de l'API, car FastAPI retourne des données au format JSON.
        """
        return dict(vars(objet))

    def vectoriser(self, segments_json: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        Vectorise une liste de segments reçus au format JSON.

        Entrée :
        - segments_json : liste de dictionnaires représentant les segments
          produits par le Service 2.

         Traitement :
        - conversion de chaque dictionnaire en objet Python ;
        - vérification de la présence du champ texte ;
        - appel du vectoriseur pour générer les embeddings ;
        - conversion des segments vectorisés en dictionnaires JSON.

        Sortie :
        - un dictionnaire contenant un message, le nombre de segments,
          et la liste des segments enrichis avec leurs embeddings.

        """
        #si aucun segment est recu, on renvoie un message d'erreur
        if segments_json is None or len(segments_json) == 0:
            return {
                "message": "Aucun segment à vectoriser.",
                "nombre_segments": 0,
                "segments": [],
            }

        segments = []

        #conversion des segments Json en objets python
        for segment_json in segments_json:
            segment = self._dict_vers_objet(segment_json)

            # Sécurité : si le champ texte n'existe pas, 
            # on met une chaîne vide pour eviter les erreurs
            if not hasattr(segment, "texte"):
                segment.texte = ""

            segments.append(segment)

        #appel nde nla classe qui realise vraiment la vectorisation
        segments_vectorises = self.vectoriseur.vectoriser_segments(segments)

        #conversion des segments vectorisés en dictionnaires JSON pour la réponse de l'API


        return {
            "message": "Vectorisation terminée avec succès.",
            "nombre_segments": len(segments_vectorises),
            "segments": [
                self._objet_vers_dict(segment)
                for segment in segments_vectorises
            ],
        }
