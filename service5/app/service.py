from typing import Any, Dict, Optional

try:
    from .recherche_document import RechercheDocument
except ImportError:
    from recherche_document import RechercheDocument


class ServiceRecherche:
    """
    Service applicatif du Service 5.

    Cette classe fait le lien entre :
    - l'API FastAPI définie dans app/main.py ;
    - le moteur de recherche défini dans app/recherche_document.py.

    Son rôle :
    - recevoir la question utilisateur ;
    - transmettre la question au moteur de recherche ;
    - récupérer les segments trouvés ;
    - construire une réponse JSON propre pour l'API.

    La vraie recherche dans Qdrant se trouve dans RechercheDocument.
    
    """

    def __init__(self):
        # Le modèle d'embedding est chargé une seule fois au démarrage.
        self.moteur_recherche = RechercheDocument()

    def rechercher(
        self,
        question: str,
        top_k: Optional[int] = None,
        filtres: Optional[Dict[str, Any]] = None,
        mots_cles_expansion: Optional[str] = None,
    ) -> Dict[str, Any]:

        #lance une recherche à partie d'une question utilisateur
        resultats = self.moteur_recherche.rechercher(
            question=question,
            top_k=top_k,
            filtres=filtres,
            mots_cles_expansion=mots_cles_expansion,
        )

        #constrcution de la reponse renvoyée à l'api
        meilleur_score = None
        if resultats:
            meilleur_score = resultats[0].get("score")

        fiable = len(resultats) > 0

        if fiable:
            message = "Recherche terminée avec succès."

        else:
            message = "Aucun segment suffisamment pertinent trouvé."


        #constructeur reponse api
        return {

            "success": True,
            "message": message,
            "question": question,
            "fiable": fiable,
            "nombre_resultats": len(resultats),
            "meilleur_score": meilleur_score,
            "seuil_score_minimum": self.moteur_recherche.score_minimum,
            "resultats": resultats,
        }

    def chemin_minio_existe(self, chemin_minio: str) -> bool:
        """
        Relais vers RechercheDocument.chemin_minio_existe (voir /api/documents/existe).
        """
        return self.moteur_recherche.chemin_minio_existe(chemin_minio)

    def obtenir_filtres_disponibles(self) -> Dict[str, Any]:
        """
        Renvoie les valeurs réellement présentes dans Qdrant pour les
        filtres proposés au front/widget (menus déroulants plutôt que
        texte libre).
        """
        return {
            "types_acte": self.moteur_recherche.obtenir_valeurs_distinctes("type_acte"),
            "numeros_jo": self.moteur_recherche.obtenir_valeurs_distinctes("numero_jo"),
            "services_emetteurs": self.moteur_recherche.obtenir_valeurs_distinctes("service_emetteur"),
            "types_document": self.moteur_recherche.obtenir_valeurs_distinctes("type_document"),
        }
