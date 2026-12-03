import math
import uuid

from qdrant_client.models import PointStruct, SparseVector

from config import ACTIVER_RECHERCHE_HYBRIDE, NOM_VECTEUR_SPARSE


class ConstructeurPointsQdrant:
    """
    Transforme des segments vectorisés (dict ou objet) en points Qdrant
    (PointStruct + payload).

    Cette classe ne touche jamais le client Qdrant : c'est de la pure
    transformation de données, séparée d'IndexationDocument pour ne pas
    mélanger cette logique avec la gestion de la collection/du client
    (création, upsert, suppression...).
    """

    def __init__(
        self,
        activer_recherche_hybride=ACTIVER_RECHERCHE_HYBRIDE,
        nom_vecteur_sparse=NOM_VECTEUR_SPARSE,
    ):
        # Recherche hybride (expérimental, branche test) : voir
        # config.py — attache le vecteur sparse calculé par Service 3
        # (segment.embedding_sparse) à chaque point, en plus du vecteur
        # dense. Désactivé par défaut : le point garde alors exactement son
        # format d'avant (vecteur dense seul, pas de dict nommé).
        self.activer_recherche_hybride = activer_recherche_hybride
        self.nom_vecteur_sparse = nom_vecteur_sparse

    def recuperer_valeur(self, objet, nom, valeur_defaut=None):
        """
        Récupère une valeur depuis un objet ou un dictionnaire.

        Cette méthode accepte les deux formats, ce qui rend le code
        compatible avec plusieurs parties du projet.
        """

        if objet is None:
            return valeur_defaut

        if isinstance(objet, dict):
            return objet.get(nom, valeur_defaut)

        return getattr(objet, nom, valeur_defaut)

    def recuperer_premiere_valeur(self, objet, noms, valeur_defaut=None):
        """
        Récupère la première valeur disponible parmi plusieurs noms possibles.

        Exemple :
        - numero_jo
        - numero_journal

        Cela permet de rester compatible avec plusieurs conventions de
        nommage. Retourne la première valeur non vide trouvée.
        """

        for nom in noms:
            valeur = self.recuperer_valeur(objet, nom, None)
            if valeur is not None and valeur != "":
                return valeur

        return valeur_defaut

    def convertir_embedding_en_liste(self, embedding):
        """
        Convertit un embedding en liste Python simple.
        Qdrant attend une liste de nombres.

        Selon le modèle d'embedding, on peut recevoir :
        - une liste Python ;
        - un tableau NumPy.
        On uniformise ces formats en liste.
        """

        if embedding is None:
            return []

        if hasattr(embedding, "tolist"):
            embedding = embedding.tolist()

        if isinstance(embedding, tuple):
            embedding = list(embedding)

        return embedding

    def embedding_est_valide(self, embedding):
        """
        Vérifie qu'un embedding est utilisable par Qdrant.

        Caractéristiques attendues :
        - ne pas être None ;
        - être convertible en liste ;
        - contenir au moins une valeur ;
        - ne contenir aucune valeur infinie/NaN.

        Si l'embedding n'est pas valide, le segment sera ignoré.
        """

        embedding = self.convertir_embedding_en_liste(embedding)

        if not isinstance(embedding, list):
            return False

        if len(embedding) == 0:
            return False

        for valeur in embedding:
            try:
                nombre = float(valeur)
                if not math.isfinite(nombre):
                    return False
            except Exception:
                return False

        return True

    def recuperer_vecteur_sparse(self, segment):
        """
        Récupère et convertit le vecteur sparse BM25 d'un segment (voir
        VectorisationDocument, segment.embedding_sparse = {"indices": [...],
        "values": [...]}) en objet SparseVector attendu par Qdrant.

        Renvoie None si le segment n'en a pas (flag désactivé côté Service 3,
        ou segment vide/ignoré à la vectorisation) — le point est alors
        construit sans vecteur sparse, jamais en erreur.
        """
        valeur = self.recuperer_valeur(segment, "embedding_sparse")
        if not valeur:
            return None

        indices = valeur.get("indices") if isinstance(valeur, dict) else None
        values = valeur.get("values") if isinstance(valeur, dict) else None

        if not indices or not values:
            return None

        return SparseVector(indices=indices, values=values)

    def detecter_dimension_embedding(self, segments):
        """
        Détecte la dimension des embeddings à partir du premier segment valide.

        La dimension est importante car une collection Qdrant ne peut pas
        mélanger des vecteurs de tailles différentes.
        """

        for segment in segments:
            embedding = self.recuperer_valeur(segment, "embedding", [])
            if self.embedding_est_valide(embedding):
                embedding = self.convertir_embedding_en_liste(embedding)
                return len(embedding)

        return None

    def creer_id_point(self, chunk_id):
        """
        Crée un UUID stable à partir du chunk_id.

        Stable veut dire :
        le même chunk_id donnera toujours le même id Qdrant.
        """

        return str(uuid.uuid5(uuid.NAMESPACE_DNS, str(chunk_id)))

    def construire_payload(self, segment):
        """
        Construit le payload Qdrant.

        C'est très important : le payload sert ensuite au Service 5 pour
        retourner les résultats et au Service 6 pour afficher les sources
        du chatbot. Il sert surtout à :
        - filtrer les résultats dans le Service 5 ;
        - afficher les sources dans le Service 6 ;
        - savoir d'où vient une réponse ;
        - retrouver le document PDF source ;
        - afficher le titre, la page, le type d'acte, etc.
        """

        chunk_id = self.recuperer_valeur(segment, "chunk_id")
        document_id = self.recuperer_valeur(segment, "document_id")

        # On accepte plusieurs noms possibles pour le titre.
        titre_document = self.recuperer_premiere_valeur(
            segment,
            ["titre_document", "titre_texte", "titre"],
            document_id,
        )

        # type_document et type_acte sont toujours identiques dans le
        # corpus (vérifié : mêmes valeurs distinctes, mêmes comptes sur
        # les 76 829 points de jo_segments) — on ne garde que type_acte.
        type_acte = self.recuperer_premiere_valeur(
            segment,
            ["type_acte", "type_document"],
            None,
        )

        numero_jo = self.recuperer_premiere_valeur(
            segment,
            ["numero_jo", "numero_journal"],
            None,
        )

        numero_acte = self.recuperer_valeur(segment, "numero_acte")
        date_publication = self.recuperer_valeur(segment, "date_publication")
        service_emetteur = self.recuperer_valeur(segment, "service_emetteur")

        titre_section = self.recuperer_valeur(segment, "titre_section")
        texte = self.recuperer_valeur(segment, "texte")

        # Contexte réellement envoyé au modèle d'embedding (titre du
        # document tronqué + section) — stocké uniquement pour pouvoir
        # auditer/debug la vectorisation d'un chunk donné, pas utilisé par
        # la recherche. Voir VectorisationDocument.construire_contexte.
        contexte_embedding = self.recuperer_valeur(segment, "contexte_embedding")

        nombre_mots = self.recuperer_valeur(segment, "nombre_mots")

        # Le chemin MinIO permet de retrouver le PDF source.
        chemin_minio = self.recuperer_premiere_valeur(
            segment,
            ["chemin_minio", "minio_path", "path_minio", "chemin_pdf", "pdf_path"],
            None,
        )

        payload = {
            # Identifiants techniques
            "chunk_id": chunk_id,
            "document_id": document_id,

            # Identifiants / références Journal Officiel
            "numero_jo": numero_jo,
            "numero_acte": numero_acte,

            # Métadonnées documentaires
            "titre_document": titre_document,
            "type_acte": type_acte,
            "date_publication": date_publication,
            "service_emetteur": service_emetteur,

            # Position / source
            # page_debut/page_fin retirés : valaient 1 pour les 76 829 points
            # de jo_segments sans exception, aucune information réelle. La
            # navigation PDF vers le bon passage utilise déjà un extrait de
            # texte comme ancre de recherche (voir gateway/main.py,
            # extraire_ancre_recherche), pas le numéro de page.
            "chemin_minio": chemin_minio,

            # Contenu du chunk
            "titre_section": titre_section,
            "texte": texte,
            "contexte_embedding": contexte_embedding,
            "ordre": self.recuperer_valeur(segment, "ordre"),
            "nombre_mots": nombre_mots,
        }

        return payload

    def construire_points(self, segments, dimension):
        """
        Transforme les segments vectorisés en points Qdrant.

        Cette méthode ignore les segments invalides et retourne :
        - la liste des points Qdrant valides ;
        - des statistiques sur les segments ignorés.
        """

        points = []

        segments_sans_embedding = 0
        segments_mauvaise_dimension = 0
        segments_sans_chunk_id = 0

        for segment in segments:
            embedding = self.recuperer_valeur(segment, "embedding", [])

            # On ignore si l'embedding est absent ou invalide.
            if not self.embedding_est_valide(embedding):
                segments_sans_embedding += 1
                continue

            embedding = self.convertir_embedding_en_liste(embedding)

            # On vérifie que tous les embeddings ont la même dimension.
            if len(embedding) != dimension:
                segments_mauvaise_dimension += 1
                continue

            chunk_id = self.recuperer_valeur(segment, "chunk_id")

            if chunk_id is None or str(chunk_id).strip() == "":
                segments_sans_chunk_id += 1
                continue

            # Recherche hybride (expérimental) : format vecteur nommé
            # {"": dense, nom_vecteur_sparse: sparse} uniquement si le flag
            # est actif ET que ce segment a effectivement un vecteur sparse
            # — sinon on garde le format historique (vecteur dense seul),
            # pour ne rien changer sur jo_segments (non migré).
            vecteur = embedding
            if self.activer_recherche_hybride:
                vecteur_sparse = self.recuperer_vecteur_sparse(segment)
                if vecteur_sparse is not None:
                    vecteur = {"": embedding, self.nom_vecteur_sparse: vecteur_sparse}

            point = PointStruct(
                id=self.creer_id_point(chunk_id),
                vector=vecteur,
                payload=self.construire_payload(segment),
            )

            points.append(point)

        statistiques = {
            "segments_sans_embedding": segments_sans_embedding,
            "segments_mauvaise_dimension": segments_mauvaise_dimension,
            "segments_sans_chunk_id": segments_sans_chunk_id,
        }

        return points, statistiques
