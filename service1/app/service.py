from typing import Any, Dict, List, Optional

from app.consolidation_document import ConsolidationDocument
from pipeline.mapping_sql import SOURCES


class ServiceConsolidation:
    """
    Service applicatif du Service 1.

    Ce fichier fait le lien entre les routes API FastAPI et la logique de consolidation SQL.

    Il ne contient pas directement les requêtes SQL.
    
    Il utilise :
    - mapping_sql.py pour connaître les sources à lire ;
    - ConsolidationDocument pour lire PostgreSQL et créer les documents ;
    - des méthodes de formatage pour retourner un JSON propre à l'API.
    
    Ce service permet notamment de consolider :
    - tous les documents ;
    - uniquement les textes normatifs et les annonces ;
    - un lot de documents après un certain dernier_id.

    Son rôle :
    - retourner un JSON propre pour le Service 2 segmentation.
    """

    def __init__(self):
        # on cree un objet ConsolidationDocument pour gérer la lecture SQL et la création des documents
        self.consolidateur = ConsolidationDocument()

    def _trouver_source(self, type_document: Optional[str]):
        """
        Retrouve une source SQL dans mapping_sql.py.

        Exemple :
        - type_document = 'texte normatif'
        - type_document = 'annonce'

        Si aucun type n'est donné, on prend toutes les sources.
        """

        #si l'uilisateur ne precise pas le type alors on lit toutes les sources SQL
        if type_document is None or type_document.strip() == "":
            return SOURCES

        sources_trouvees = []

        for source in SOURCES:
            if source.get("type_document") == type_document:
                sources_trouvees.append(source)

        return sources_trouvees

    def _document_consolide_vers_dict(self, document_consolide) -> Dict[str, Any]:
        """
        Convertit un DocumentConsolide en dictionnaire JSON.

        On ne passe pas par document.to_dict(),
        car dans le projet les pages peuvent être des dictionnaires.
        """
        document = document_consolide.document

        return {
            "id_source": document_consolide.id_source,
            "document_id": document.document_id,
            "titre": document.titre,
            "type_document": document.type_document,
            "themes": document.themes,
            "version": document.version,
            "date_publication": document.date_publication,
            "service_emetteur": document.service_emetteur,
            "hash": document.hash,
            "nombre_pages": document.nombre_pages,
            "pages": document.pages,
            "metadonnees": document_consolide.metadonnees,
        }
    

    #c'est la methode principale qui consolide un lot de documents 
    def consolider_lot(
        self,
        type_document: Optional[str] = None,
        dernier_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Lit un lot de documents depuis PostgreSQL.

        dernier_id permet de reprendre après une certaine ligne SQL.
        dernier_id = 100 veut dire lire les documents après l'id 100.

        dernier_id n'a de sens que pour UNE source précise : chaque source
        SQL a sa propre plage d'id indépendante (texte_normatif et annonce
        démarrent chacune à 1), donc un même dernier_id appliqué à
        plusieurs sources à la fois (type_document=None ou trop générique)
        ferait silencieusement sauter des documents dans toutes les
        sources sauf la première. Refusé explicitement plutôt que de
        produire un résultat faux sans avertissement (voir audit backend
        2026-07-16).
        """
        sources = self._trouver_source(type_document)

        if dernier_id is not None and len(sources) > 1:
            raise ValueError(
                "dernier_id ne peut être utilisé qu'avec un type_document précis "
                "(une seule source SQL) : chaque source a sa propre plage d'id, "
                "un dernier_id partagé entre plusieurs sources produirait un "
                "résultat faux."
            )

        if len(sources) == 0:
            return {
                "message": "Aucune source SQL trouvée pour ce type_document.",
                "nombre_documents": 0,
                "documents": [],
            }

        documents = []

        for source in sources:
            lignes = self.consolidateur.lire_lot(
                requete_base=source["requete_base"],
                colonne_id=source["colonne_id"],
                dernier_id=dernier_id,
            )

            for ligne in lignes:
                document_consolide = self.consolidateur.consolider_ligne(
                    source=source,
                    ligne=ligne,
                )

                documents.append(
                    self._document_consolide_vers_dict(document_consolide)
                )

        return {
            "message": "Consolidation terminée avec succès.",
            "nombre_documents": len(documents),
            "documents": documents,
        }

    def compter(self, type_document: Optional[str] = None) -> Dict[str, Any]:
        """
        Compte le nombre réel de documents disponibles en base pour un type
        de document, avec l'id min et max.

        Sert de vérité de référence pour détecter un trou d'ingestion (voir
        OrchestrateurIngestion.ingerer_source) : contrairement au fichier de
        checkpoint, qui ne fait que mémoriser un dernier id sans le
        vérifier, ce comptage interroge la base SQL directement.
        """
        sources = self._trouver_source(type_document)

        total = 0
        id_min = None
        id_max = None

        for source in sources:
            comptage = self.consolidateur.compter_lot(
                requete_base=source["requete_base"],
                colonne_id=source["colonne_id"],
            )
            total += comptage.get("total") or 0

            source_min = comptage.get("id_min")
            source_max = comptage.get("id_max")

            if source_min is not None and (id_min is None or source_min < id_min):
                id_min = source_min
            if source_max is not None and (id_max is None or source_max > id_max):
                id_max = source_max

        return {
            "type_document": type_document,
            "total": total,
            "id_min": id_min,
            "id_max": id_max,
        }
