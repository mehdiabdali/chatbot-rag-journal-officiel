"""
Service 4 : Indexation Qdrant.

Rôle du fichier :
- recevoir des segments déjà vectorisés par le Service 3 ;
- créer ou vérifier la collection Qdrant ;
- transformer chaque segment en point Qdrant (délégué à
  ConstructeurPointsQdrant : validation d'embedding, construction du
  payload, id stable) ;
- envoyer les points dans Qdrant avec un upsert ;
- permettre la mise à jour des métadonnées sans recalculer les vecteurs ;
- permettre la suppression des anciens chunks d'un document ;
- retourner des informations sur la collection Qdrant.

Le Service 4 ne crée pas les embeddings.
Il reçoit des segments qui possèdent déjà un champ `embedding`.
"""

import time
from pathlib import Path

from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    FieldCondition,
    Filter,
    FilterSelector,
    HasIdCondition,
    MatchValue,
    Modifier,
    PayloadSchemaType,
    SparseIndexParams,
    SparseVectorParams,
    TextIndexParams,
    TokenizerType,
    VectorParams,
)

from config import (
    COLLECTION_QDRANT,
    QDRANT_HOST,
    QDRANT_PORT,
    TAILLE_LOT_UPSERT,
    ACTIVER_RECHERCHE_HYBRIDE,
    NOM_VECTEUR_SPARSE,
)
try:
    from .construction_points_qdrant import ConstructeurPointsQdrant
except ImportError:
    from construction_points_qdrant import ConstructeurPointsQdrant


class IndexationDocument:
    """
    Service 4 : Indexation / Stockage Qdrant.
    Elle contient toute la logique d'indexation dans Qdrant.

    Rôle :
    - se connecter à Qdrant ;
    - recevoir des segments déjà vectorisés par le Service 3 ;
    - vérifier que les embeddings sont valides ;
    - créer la collection Qdrant si elle n'existe pas ;
    - stocker les vecteurs dans Qdrant ;
    - stocker les métadonnées utiles dans le payload ;
    - permettre au Service 5 et au Service 6 d'afficher les sources du Journal Officiel.

    Nouveau contexte Journal Officiel :
    - les documents viennent de PostgreSQL ;
    - les segments contiennent les métadonnées SQL ;
    - le payload Qdrant doit garder les infos nécessaires pour citer les sources :
      numéro JO, date, type acte, titre, page, chemin MinIO.
    """

    def __init__(
        self,
        nom_collection=COLLECTION_QDRANT,
        utiliser_serveur=True,
        host=QDRANT_HOST,
        port=QDRANT_PORT,
        chemin_stockage="qdrant_data",
        taille_lot=TAILLE_LOT_UPSERT,
    ):
        self.nom_collection = nom_collection
        self.taille_lot = taille_lot
        self.chemin_stockage = Path(chemin_stockage)

        if utiliser_serveur:
            self.client = QdrantClient(host=host, port=port)
        else:
            self.client = QdrantClient(path=str(self.chemin_stockage))

        # Transformation segment -> point Qdrant (payload, embedding, id) :
        # logique pure séparée ici, sans dépendance au client Qdrant.
        self.constructeur = ConstructeurPointsQdrant()

        # Recherche hybride (expérimental, branche test) : voir config.py.
        self.activer_recherche_hybride = ACTIVER_RECHERCHE_HYBRIDE
        self.nom_vecteur_sparse = NOM_VECTEUR_SPARSE

        # Champs souvent utilisés comme filtres dans le Service 5.
        self.champs_filtrables = {
            "document_id": PayloadSchemaType.KEYWORD,
            "chunk_id": PayloadSchemaType.KEYWORD,
            "type_document": PayloadSchemaType.KEYWORD,
            "type_acte": PayloadSchemaType.KEYWORD,
            "numero_jo": PayloadSchemaType.KEYWORD,
            "numero_acte": PayloadSchemaType.KEYWORD,
            "date_publication": PayloadSchemaType.KEYWORD,
            "service_emetteur": PayloadSchemaType.KEYWORD,
            "page_debut": PayloadSchemaType.INTEGER,
            "page_fin": PayloadSchemaType.INTEGER,
            # Utilisé par le Service 5 (/api/documents/existe) pour
            # vérifier qu'un chemin demandé à la gateway correspond
            # réellement à un document indexé avant de le servir depuis
            # MinIO — sans index, un COUNT filtré sur ce champ est un scan
            # complet de la collection à chaque PDF demandé.
            "chemin_minio": PayloadSchemaType.KEYWORD,
        }

        # Index full-text pour MatchText (Service 5 recherche hybride).
        # Sans ces index, MatchText retourne zéro résultat.
        self._schema_texte = TextIndexParams(
            type="text",
            tokenizer=TokenizerType.WORD,
            min_token_len=3,
            lowercase=True,
        )
        # Champs sur lesquels on veut autoriser la recherche texte.
        self.champs_texte = ["texte", "titre_document"]

    # ------------------------------------------------------------------
    # Gestion collection Qdrant
    # ------------------------------------------------------------------
    def collection_existe(self):
        """
        Vérifie si la collection Qdrant existe déjà.
        Une collection est l'équivalent d'une table dans Qdrant :
        elle contient les points vectoriels du projet.
        """
        return self.client.collection_exists(collection_name=self.nom_collection)

    def recuperer_dimension_collection(self):
        """
        Récupère la dimension de la collection Qdrant existante.

        Cette méthode sert à vérifier que les nouveaux embeddings sont
        compatibles avec la collection déjà créée.
        """

        if not self.collection_existe():
            return None

        info_collection = self.client.get_collection(
            collection_name=self.nom_collection
        )

        vecteurs = info_collection.config.params.vectors

        # La collection utilise un seul vecteur nommé par défaut.
        if hasattr(vecteurs, "size"):
            return vecteurs.size

        # Cas où Qdrant retourne une structure de vecteurs nommés.
        if isinstance(vecteurs, dict) and len(vecteurs) > 0:
            premier_vecteur = list(vecteurs.values())[0]
            if hasattr(premier_vecteur, "size"):
                return premier_vecteur.size

        return None

    def verifier_dimension_collection(self, dimension):
        """
        Vérifie que la dimension des nouveaux embeddings correspond à la collection.
        """

        dimension_collection = self.recuperer_dimension_collection()

        if dimension_collection is None:
            return

        if dimension_collection != dimension:
            raise ValueError(
                "Dimension incompatible avec la collection Qdrant existante. "
                f"Collection : {dimension_collection} | "
                f"Nouveaux embeddings : {dimension}. "
                "Il faut utiliser le même modèle d'embedding que celui utilisé "
                "pour créer la collection."
            )

    def creer_collection_si_absente(self, dimension):
        """
        Crée la collection si elle n'existe pas.
        Si elle existe déjà, vérifie la dimension.

        Distance.COSINE :
        permet de comparer deux vecteurs selon leur orientation.
        C'est très courant pour les embeddings de texte.
        """

        if self.collection_existe():
            self.verifier_dimension_collection(dimension)
        else:
            arguments_creation = {
                "collection_name": self.nom_collection,
                "vectors_config": VectorParams(
                    size=dimension,
                    distance=Distance.COSINE,
                ),
            }

            # Recherche hybride (expérimental) : Qdrant n'autorise pas
            # d'ajouter un vecteur à une collection déjà créée (testé
            # directement — erreur "Not existing vector name error" aussi
            # bien en client Python qu'en REST brut), donc ce champ ne peut
            # être déclaré qu'à la création. Sans effet sur une collection
            # déjà existante (jo_segments, non migré) : ce bloc ne s'exécute
            # que dans le "else" ci-dessus (collection absente).
            if self.activer_recherche_hybride:
                arguments_creation["sparse_vectors_config"] = {
                    self.nom_vecteur_sparse: SparseVectorParams(
                        index=SparseIndexParams(on_disk=False),
                        modifier=Modifier.IDF,
                    )
                }

            self.client.create_collection(**arguments_creation)

            print("Collection Qdrant créée :", self.nom_collection)

        # Après création ou vérification de la collection,
        # on crée les index du payload.
        self.creer_index_payload()

    def creer_index_payload(self):
        """
        Crée les index sur les champs filtrables et full-text du payload.

        1. Index KEYWORD / INTEGER
           Ils servent aux filtres exacts.
           Exemple :
           - type_document = "annonce"
           - numero_jo = "..."
           - page_debut = 2

        2. Index TEXT
           Ils servent à faire de la recherche textuelle.
           Exemple :
           - chercher un mot dans le texte ;
           - chercher un mot dans le titre_document.

        Le try/except permet d'éviter une erreur si l'index existe déjà.
        """

        for champ, type_index in self.champs_filtrables.items():
            try:
                self.client.create_payload_index(
                    collection_name=self.nom_collection,
                    field_name=champ,
                    field_schema=type_index,
                )
            except Exception as erreur:
                # Le cas le plus courant est bénin (l'index existe déjà),
                # mais une vraie panne ici (Qdrant down, champ mal typé...)
                # passait inaperçue auparavant : loggée pour rester
                # diagnosticable sans bloquer le service pour autant.
                print(f"Index payload '{champ}' non (re)créé (ignoré) :", erreur)

        for champ in self.champs_texte:
            try:
                self.client.create_payload_index(
                    collection_name=self.nom_collection,
                    field_name=champ,
                    field_schema=self._schema_texte,
                )
            except Exception as erreur:
                # Même logique que ci-dessus : le cas courant (index texte
                # déjà existant) est bénin, mais on ne veut plus l'avaler
                # sans trace.
                print(f"Index texte '{champ}' non (re)créé (ignoré) :", erreur)

    # ------------------------------------------------------------------
    # Méthode principale utilisée par ingestion_sql.py
    # ------------------------------------------------------------------
    def indexer_segments(self, segments):
        """
        Indexe directement une liste de segments vectorisés.

        C'est la méthode appelée par ingestion_sql.py :
            self.indexeur.indexer_segments(segments_du_lot)

        Elle est appelée par :
        - ServiceIndexation.indexer() ;
        - éventuellement ingestion_sql.py ;
        - éventuellement d'anciens scripts ou tests.

        Étapes :
        1. vérifier qu'il y a des segments ;
        2. détecter la dimension des embeddings ;
        3. créer ou vérifier la collection Qdrant ;
        4. transformer les segments en points Qdrant ;
        5. supprimer les anciens chunks des documents concernés ;
        6. envoyer les nouveaux points dans Qdrant avec upsert ;
        7. afficher les statistiques d'indexation.

        Retour :
        - le nombre de points réellement indexés.
        """

        if segments is None or len(segments) == 0:
            print("Aucun segment à indexer.")
            return 0

        # On détecte la dimension à partir du premier embedding valide.
        dimension = self.constructeur.detecter_dimension_embedding(segments)

        if dimension is None:
            print("Aucun embedding valide trouvé dans le lot.")
            return 0

        # Création de la collection si elle n'existe pas,
        # ou vérification de la dimension si elle existe déjà.
        self.creer_collection_si_absente(dimension)

        # Transformation des segments en points Qdrant.
        points, statistiques = self.constructeur.construire_points(segments, dimension)

        if len(points) == 0:
            print("Aucun point Qdrant créé.")
            return 0

        # Ids des nouveaux points, groupés par document_id : sert plus bas à
        # ne supprimer, une fois l'upsert terminé, que les anciens chunks
        # devenus obsolètes (ex. article retiré lors d'une re-segmentation) —
        # jamais tous les chunks d'un coup avant réécriture, pour ne pas
        # laisser le document sans aucun chunk cherchable si l'upsert échoue
        # en cours de route.
        ids_par_document = {}
        for point in points:
            document_id = point.payload.get("document_id")
            if document_id is not None and str(document_id).strip() != "":
                ids_par_document.setdefault(document_id, []).append(point.id)

        # Envoi des points dans Qdrant AVANT toute suppression. Les ids sont
        # des UUID stables dérivés du chunk_id (voir creer_id_point), donc
        # l'upsert remplace déjà les chunks inchangés à la même place — pas
        # besoin de tout supprimer avant réécriture. Si cette étape échoue,
        # les anciens chunks du document restent intacts et cherchables.
        # L'envoi est fait par lots pour éviter d'envoyer trop de points
        # en une seule requête.
        self.upsert_par_lots(points)

        # Nettoyage : on ne supprime que les chunks devenus obsolètes pour
        # chaque document du lot (ceux que l'upsert ci-dessus n'a pas
        # réécrits), jamais les chunks qu'on vient de réécrire.
        for document_id, ids_conserves in ids_par_document.items():
            self.supprimer_document(
                document_id, afficher_message=False, exclure_ids=ids_conserves
            )

        print(
            "Indexation terminée :",
            len(points),
            "segment(s) indexé(s) dans Qdrant."
        )

        # Affichage des segments ignorés.
        if statistiques["segments_sans_embedding"] > 0:
            print(
                "Segments ignorés sans embedding valide :",
                statistiques["segments_sans_embedding"],
            )

        if statistiques["segments_mauvaise_dimension"] > 0:
            print(
                "Segments ignorés avec mauvaise dimension :",
                statistiques["segments_mauvaise_dimension"],
            )

        if statistiques["segments_sans_chunk_id"] > 0:
            print(
                "Segments ignorés sans chunk_id :",
                statistiques["segments_sans_chunk_id"],
            )

        return len(points)

    def mettre_a_jour_payload(self, document_id, metadonnees):
        """
        Met à jour UNIQUEMENT les métadonnées (payload) de tous les segments
        d'un document, SANS toucher au vecteur ni le recalculer.

        Cas d'utilisation :
        - ajouter un chemin MinIO après coup ;
        - corriger un type_acte ;
        - corriger un numero_jo ;
        - compléter une date_publication ;
        - ajouter une métadonnée manquante.

        Qdrant fusionne les nouvelles clés avec le payload existant.
        Les autres champs déjà présents sont conservés.
        """
        if document_id is None or document_id == "":
            return 0
        if not self.collection_existe():
            return 0

        # Filtre Qdrant : on cible tous les points dont le payload
        # contient l'id du document.
        filtre = Filter(
            must=[FieldCondition(key="document_id", match=MatchValue(value=document_id))]
        )
        try:
            self.client.set_payload(
                collection_name=self.nom_collection,
                payload=metadonnees,
                points=filtre,
                wait=True,
            )
        except TypeError:
            # Compatibilité avec certaines versions du client.
            self.client.set_payload(
                collection_name=self.nom_collection,
                payload=metadonnees,
                points_selector=FilterSelector(filter=filtre),
                wait=True,
            )
        return 1

    def indexer_document(self, document):
        """
        Ancienne compatibilité : indexe un document qui contient document.segments.

        Elle permet d'indexer un document complet qui possède déjà
        un attribut ou une clé `segments`.

        Utile si certains tests ou anciens scripts appellent encore :
            indexer_document(document)

        Aujourd'hui, la méthode principale est plutôt :
            indexer_segments(segments)
        """

        if document is None:
            print("Aucun document à indexer.")
            return 0

        segments = self.constructeur.recuperer_valeur(document, "segments", [])

        if segments is None or len(segments) == 0:
            document_id = self.constructeur.recuperer_valeur(document, "document_id", "inconnu")
            print("Aucun segment à indexer pour le document :", document_id)
            return 0

        return self.indexer_segments(segments)

    def _avec_retry(self, fonction, tentatives=3, delai_base=0.5):
        """
        Exécute fonction() avec quelques tentatives en cas d'erreur réseau
        transitoire vers Qdrant (coupure brève, timeout ponctuel), plutôt
        que de faire échouer tout un lot d'indexation pour un aléa
        momentané. Pas de retry infini : après tentatives échecs, l'erreur
        remonte normalement.
        """
        for tentative in range(1, tentatives + 1):
            try:
                return fonction()
            except Exception as erreur:
                if tentative == tentatives:
                    raise
                print(
                    f"Appel Qdrant échoué (tentative {tentative}/{tentatives}), "
                    f"nouvel essai : {erreur}"
                )
                time.sleep(delai_base * tentative)

    def upsert_par_lots(self, points):
        """
        Envoie les points dans Qdrant par lots.

        Upsert signifie :
        - insert si le point n'existe pas ;
        - update/remplacement si le point existe déjà.
        """

        total = 0

        for debut in range(0, len(points), self.taille_lot):
            fin = debut + self.taille_lot
            lot = points[debut:fin]

            self._avec_retry(lambda lot=lot: self.client.upsert(
                collection_name=self.nom_collection,
                points=lot,
                wait=True,
            ))

            total += len(lot)

        return total

    # ------------------------------------------------------------------
    # Suppression / remplacement
    # ------------------------------------------------------------------
    def supprimer_document(self, document_id, afficher_message=True, exclure_ids=None):
        """
        Supprime les chunks d'un document dans Qdrant.

        exclure_ids (optionnel) : ids de points à conserver même s'ils
        appartiennent à ce document. Utilisé par indexer_segments pour ne
        nettoyer que les chunks devenus obsolètes après avoir déjà upserté
        les nouveaux, plutôt que de tout supprimer avant réécriture (voir
        indexer_segments).
        """

        if document_id is None or str(document_id).strip() == "":
            if afficher_message:
                print("Impossible de supprimer : document_id vide.")
            return

        if not self.collection_existe():
            return

        # On supprime tous les points dont le payload contient le
        # document_id demandé, sauf ceux listés dans exclure_ids.
        filtre = Filter(
            must=[
                FieldCondition(
                    key="document_id",
                    match=MatchValue(value=document_id),
                )
            ],
            must_not=[HasIdCondition(has_id=list(exclure_ids))] if exclure_ids else None,
        )

        self._avec_retry(lambda: self.client.delete(
            collection_name=self.nom_collection,
            points_selector=FilterSelector(filter=filtre),
            wait=True,
        ))

        if afficher_message:
            print("Segments supprimés dans Qdrant pour le document :", document_id)

    # ------------------------------------------------------------------
    # Informations / debug
    # ------------------------------------------------------------------
    def informations_collection(self):
        """
        Retourne quelques informations sur la collection Qdrant.

        Cette méthode est appelée par :
            GET /api/collection

        Elle permet de vérifier :
        - si la collection existe ;
        - combien de points elle contient ;
        - quelle est la dimension des vecteurs.
        """

        if not self.collection_existe():
            return {
                "existe": False,
                "collection": self.nom_collection,
                "nombre_points": 0,
                "dimension": None,
            }

        info_collection = self.client.get_collection(
            collection_name=self.nom_collection
        )

        return {
            "existe": True,
            "collection": self.nom_collection,
            "nombre_points": info_collection.points_count,
            "dimension": self.recuperer_dimension_collection(),
        }

    def afficher_informations_collection(self):
        """
        Affiche les informations de la collection Qdrant dans le terminal.
        Cette méthode sert surtout au debug local.
        """

        infos = self.informations_collection()

        print()
        print("===== Informations Qdrant =====")
        print("Collection :", infos["collection"])
        print("Existe :", infos["existe"])
        print("Nombre de points :", infos["nombre_points"])
        print("Dimension :", infos["dimension"])
        print("===============================")
        print()

    def fermer(self):
        """
        Ferme proprement la connexion Qdrant.
        C'est utile si le service ou un script veut libérer la connexion
        proprement à la fin de l'exécution.
        """

        self.client.close()
