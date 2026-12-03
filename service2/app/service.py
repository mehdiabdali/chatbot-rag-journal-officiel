"""
Couche applicative du Service 2 - Segmentation.

Ce fichier fait le lien entre l'API FastAPI et la logique métier.
Il transforme le document JSON reçu par l'API en objet exploitable,
l'envoie au segmenteur, puis prépare une réponse compatible JSON.
"""

from typing import Any, Dict

#permet de lancer le service aussi bien comme package Python que en local.

try:
    from .segmentation_document import SegmentationDocument
except ImportError:
    from segmentation_document import SegmentationDocument


class DocumentAPI:
    """
    Représente un document reçu par l'API de segmentation.

    Adaptateur entre le JSON reçu par FastAPI et le code métier.

    Il accepte maintenant les champs du Journal Officiel venant de PostgreSQL :
    type_acte, numero_jo, numero_acte, date_publication, service_emetteur,
    chemin_minio, etc.
    """

    def __init__(self, donnees: Dict[str, Any]):
        """
        Initialise un document à partir des données JSON reçues.

        Les champs principaux sont normalisés :
        - identifiant du document ;
        - titre ;
        - type de document ;
        - pages ou texte brut ;
        - métadonnées du Journal Officiel.
        """
        self.document_id = (
            donnees.get("document_id")
            or donnees.get("id_document")
            or donnees.get("id")
            or "document_sans_id"
        )

        self.titre = (
            donnees.get("titre")
            or donnees.get("titre_document")
            or donnees.get("titre_texte")
            or "Document sans titre"
        )

        self.type_document = (
            donnees.get("type_document")
            or donnees.get("type")
            or "document inconnu"
        )

        self.themes = donnees.get("themes", []) or []

        pages = donnees.get("pages") or []

        #certains documents n'ont pas de pages mais un texte brut. 
        # On crée une page unique pour la segmentation.
        if not pages:
            texte = donnees.get("texte") or donnees.get("content") or donnees.get("texte_document")
            if texte:
                pages = [{"page": donnees.get("page", 1), "texte": texte}]

        self.pages = pages
        self.segments = []

        # Métadonnées Journal Officiel.
        self.type_acte = donnees.get("type_acte") or donnees.get("type_texte")
        self.numero_jo = donnees.get("numero_jo") or donnees.get("numero_journal")
        self.numero_acte = donnees.get("numero_acte")
        self.date_publication = donnees.get("date_publication")
        self.service_emetteur = donnees.get("service_emetteur")
        self.chemin_minio = (
            donnees.get("chemin_minio")
            or donnees.get("minio_path")
            or donnees.get("path_minio")
            or donnees.get("chemin_pdf")
            or donnees.get("pdf_path")
        )

        # Alias utiles si les services suivants les utilisent.
        self.type_texte = donnees.get("type_texte") or self.type_acte or self.type_document
        self.titre_texte = donnees.get("titre_texte") or self.titre
        self.numero_journal = donnees.get("numero_journal") or self.numero_jo
        self.id_journal = donnees.get("id_journal")
        self.id_texte = donnees.get("id_texte") or self.document_id

        # On garde aussi les futurs champs éventuels sans casser l'API.
        for cle, valeur in donnees.items():
            if not hasattr(self, cle):
                setattr(self, cle, valeur)

    def ajouter_segment(self, segment):
        """
        Ajoute un segment au document.

        Cette méthode permet de garder une structure proche du modèle métier,
        même si la segmentation renvoie principalement une liste de segments.
        """
        self.segments.append(segment)


def convertir_en_json(objet: Any) -> Any:
    """
    Convertit un objet Python en structure compatible JSON.

    Cette fonction est utilisée avant de renvoyer la réponse FastAPI.
    Elle gère les listes, dictionnaires et objets classiques (aucune
    dataclass utilisée dans ce service — pas de branche is_dataclass/asdict
    ici, ça n'arriverait jamais).

    Cas particulier :
    les métadonnées ajoutées dynamiquement aux segments sont conservées :
    vars(objet), utilisé plus bas pour les objets classiques, les inclut
    déjà nativement.
    """

    if isinstance(objet, list):
        return [convertir_en_json(element) for element in objet]

    if isinstance(objet, dict):
        return {
            cle: convertir_en_json(valeur)
            for cle, valeur in objet.items()
        }

    if hasattr(objet, "__dict__"):
        return {
            cle: convertir_en_json(valeur)
            for cle, valeur in vars(objet).items()
        }

    return objet


class ServiceSegmentation:
    """
    Service applicatif du Service 2.

    Il fait le lien entre l'API FastAPI et la logique métier de segmentation.

    Cette classe orchestre le traitement :
    - réception du document sous forme de dictionnaire ;
    - adaptation en objet DocumentAPI ;
    - appel de la logique de segmentation ;
    - préparation de la réponse JSON.

    """

    def __init__(self):
        #initialise le moteir de segmentation utilisé par le service
        self.segmenteur = SegmentationDocument()

    def segmenter(self, donnees_document: Dict[str, Any]) -> Dict[str, Any]:
        """
        Segmente un document reçu depuis l'API.

        Entrée :
            Dictionnaire contenant le document consolidé.

        Sortie :
            Dictionnaire contenant le message de succès, l'identifiant
            du document, le nombre de segments et la liste des segments.
        """
        document = DocumentAPI(donnees_document)

        segments = self.segmenteur.segmenter_document(document)
        segments_json = convertir_en_json(segments)

        return {
            "message": "Segmentation terminée avec succès.",
            "document_id": document.document_id,
            "nombre_segments": len(segments_json),
            "segments": segments_json,
        }