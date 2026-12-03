import re

from sentence_transformers import SentenceTransformer
from config import (
    MODELE_EMBEDDING,
    TAILLE_LOT_EMBEDDING,
    ACTIVER_RECHERCHE_HYBRIDE,
    MODELE_SPARSE,
)


class VectorisationDocument:
    """
    Cette classe correspond au Service 3 : Vectorisation.

    Rôle :
    - recevoir les segments produits par le Service 2 ;
    - lire le texte de chaque segment ;
    - générer un embedding pour chaque texte ;
    - ajouter cet embedding dans le champ segment.embedding.

    Un embedding est un vecteur numérique qui représente le sens d'un texte.
    Ces embeddings seront ensuite utilisés par le Service 4 pour l'indexation
    dans Qdrant.

    Important :
    Le modèle d'embedding utilisé ici doit être le même que celui utilisé
    dans le Service 5 pour vectoriser les questions utilisateur.

    """

    # Longueur max du titre inséré dans le contexte d'un chunk. Les titres
    # normaux font 180-235 caractères ; ce plafond sert de garde-fou contre
    # les titres pollués (un cas mesuré à 3000 caractères, l'exposé des
    # motifs de la loi collé au titre) sans avoir à détecter ce marqueur
    # précisément pour l'instant.
    LONGUEUR_MAX_TITRE_CONTEXTE = 300

    def __init__(
        self,
        modele=MODELE_EMBEDDING,
        batch_size=TAILLE_LOT_EMBEDDING,
        activer_recherche_hybride=ACTIVER_RECHERCHE_HYBRIDE,
        modele_sparse=MODELE_SPARSE,
    ):
        """
        Le constructeur charge le modèle d'embedding.

        Le modèle est chargé une seule fois.
        Comme ça, on évite de le recharger pour chaque segment.

        modele :
        - nom du modèle utilisé pour créer les embeddings.

        batch_size :
        - nombre de textes vectorisés en même temps.
        - vient de TAILLE_LOT_EMBEDDING par défaut (auparavant ignoré par
          erreur : ce paramètre était figé à 32 en dur ici, la variable
          d'environnement n'avait donc jamais d'effet réel).
        """

        # On garde le nom du modèle dans un attribut.
        self.modele_nom = modele

        # On garde la taille du batch.
        #c'est le nombre de textes que le modèle va vectoriser en même temps.
        self.batch_size = batch_size

        # Chargement du modèle SentenceTransformer.
        #C'est ce modèle qui transforme les textes en vecteurs numériques.
        self.modele = SentenceTransformer(self.modele_nom)

        # Recherche hybride (expérimental, branche test) : vecteur sparse
        # BM25 calculé en plus du vecteur dense, sur EXACTEMENT le même
        # texte (contexte + texte du chunk, voir construire_contexte) —
        # voir Service 5 pour la partie requête/fusion. Chargé seulement si
        # le flag est actif : sur le chemin par défaut (désactivé), aucun
        # coût supplémentaire au démarrage.
        self.activer_recherche_hybride = activer_recherche_hybride
        self.modele_sparse = None
        if self.activer_recherche_hybride:
            from fastembed import SparseTextEmbedding

            self.modele_sparse = SparseTextEmbedding(
                model_name=modele_sparse, language="french"
            )

    def nettoyer_texte(self, texte):
        """
        Nettoie légèrement le texte avant la vectorisation.
        
        Le nettoyage principal a déjà été fait par les Services 1 et 2.
        Ici, on sécurise seulement le texte pour éviter :
        - les valeurs None ;
        - les textes composés uniquement d'espaces ;
        - les espaces multiples.

        On a en sortie une chaine de caractere propre

        """

        if texte is None:
            return ""

        texte = str(texte)

        #remplace plusieurs espaces, retour à la ligne ou tabulation
        #par un seul espace
        texte = re.sub(r"\s+", " ", texte)

        return texte.strip()

    def construire_contexte(self, segment):
        """
        Construit un préfixe de contexte à ajouter avant le texte du chunk,
        uniquement pour le calcul de l'embedding (pas pour le texte stocké
        dans Qdrant).

        Pourquoi : beaucoup de chunks sont des clauses génériques ("Le
        Secrétaire général est chargé de l'exécution du présent arrêté.")
        qui ne mentionnent jamais le sujet réel du document (nom d'une
        société, d'un programme, d'un bénéficiaire...). Cette info est
        présente dans titre_document, mais absente du chunk lui-même : sans
        contexte, aucun embedding ne peut relier une question sur ce sujet
        à ce chunk. Voir le diagnostic du gap de recall (q02/q05/q06/q11 du
        golden set de service-5-recherche).

        Contexte limité à titre_document (tronqué) + titre_section — pas de
        type_document/type_acte : "texte normatif"/"annonce" ne distingue
        aucun document en particulier, ça n'aide à résoudre aucun des cas
        diagnostiqués. Le titre est tronqué pour éviter qu'un titre pollué
        (cas mesuré à 3000 caractères sur un document réel) ne domine
        l'embedding, voire ne pousse le texte du chunk hors de la fenêtre
        du modèle (limite de tokens du SentenceTransformer).
        """

        titre_document = self.nettoyer_texte(
            self.recuperer_attribut(segment, "titre_document")
        )
        titre_section = self.nettoyer_texte(
            self.recuperer_attribut(segment, "titre_section")
        )

        if len(titre_document) > self.LONGUEUR_MAX_TITRE_CONTEXTE:
            titre_document = titre_document[:self.LONGUEUR_MAX_TITRE_CONTEXTE].rsplit(" ", 1)[0]

        morceaux = [m for m in (titre_document, titre_section) if m]
        return " — ".join(morceaux)

    def recuperer_attribut(self, segment, nom):
        """
        Récupère un attribut d'un segment, qu'il soit objet ou dict — même
        tolérance de format que le reste du pipeline (voir
        ConstructeurPointsQdrant.recuperer_valeur côté Service 4).
        """

        if segment is None:
            return None

        if isinstance(segment, dict):
            return segment.get(nom)

        return getattr(segment, nom, None)

    def vectoriser_segments(self, segments):
        """
        Entrée :
        - segments : liste d'objets représentant les chunks produits
        par le Service 2.

        Traitement :
        - récupère le texte de chaque segment ;
        - ignore les textes vides ;
        - envoie les textes au modèle SentenceTransformer ;
        - ajoute l'embedding obtenu dans segment.embedding.

        Exemple :
        segment.texte = "Toute absence doit être justifiée"

        devient :
        segment.embedding = [0.12, -0.45, 0.08, ...]
        """

        # Si la liste est vide, on retourne une liste vide.
        if segments is None or len(segments) == 0:
            return []

        # Liste des textes que le modèle va vectoriser.
        textes = []

        # Liste des segments qui ont vraiment un texte.
        segments_a_vectoriser = []

        # On prépare uniquement les segments non vides.
        for segment in segments:
            texte = self.nettoyer_texte(segment.texte)

            if texte == "":
                # Segment vide : on ne crée pas d'embedding.
                segment.embedding = []
                continue

            # Le contexte (titre du document + section) n'est ajouté que
            # pour le calcul de l'embedding — segment.texte n'est pas
            # modifié, il reste le texte brut stocké dans Qdrant et affiché
            # à l'utilisateur. Voir construire_contexte().
            contexte = self.construire_contexte(segment)
            texte_pour_embedding = f"{contexte}\n\n{texte}" if contexte else texte

            # SentenceTransformer.encode() tronque silencieusement tout
            # texte dépassant max_seq_length, sans avertissement : une
            # partie du chunk (la fin, potentiellement le plus important)
            # serait alors ignorée pour l'embedding sans que personne ne le
            # sache. On vérifie ici pour au moins le savoir a posteriori
            # (voir audit backend 2026-07-16).
            max_longueur = getattr(self.modele, "max_seq_length", None)
            if max_longueur:
                nb_tokens = len(self.modele.tokenizer.encode(texte_pour_embedding))
                if nb_tokens > max_longueur:
                    print(
                        f"AVERTISSEMENT : segment {self.recuperer_attribut(segment, 'chunk_id')} "
                        f"tronqué par le tokenizer ({nb_tokens} tokens > {max_longueur} max) — "
                        f"une partie du texte est ignorée pour son embedding."
                    )

            # Stocké tel quel sur le segment (repris par Service 4 dans le
            # payload Qdrant, champ "contexte_embedding") uniquement à des
            # fins d'audit/debug pendant la migration — permet de vérifier
            # exactement ce qui a été envoyé au modèle pour un chunk donné
            # sans avoir à reconstruire la troncature à la main. Pas utilisé
            # par la recherche elle-même.
            segment.contexte_embedding = contexte

            textes.append(texte_pour_embedding)
            segments_a_vectoriser.append(segment)

        # Si aucun segment n'a de texte utile
        # on arrête proprement.
        if len(textes) == 0:
            print("Aucun segment avec texte à vectoriser.")
            return segments

        # Le modèle transforme les textes en embeddings.
        # batch_size : on encode par paquets pour aller vite tout en
        # maîtrisant la mémoire. C'est essentiel quand on traite des
        # milliers de segments d'un coup (ingestion du Journal Officiel).
        embeddings = self.modele.encode(
            textes,
            batch_size=self.batch_size,
            show_progress_bar=True,
            normalize_embeddings=True
        )

        # On associe chaque segment avec son embedding.
        for segment, embedding in zip(segments_a_vectoriser, embeddings):
            # On convertit l'embedding en liste Python
            # pour pouvoir l'enregistrer ensuite en JSON.
            segment.embedding = embedding.tolist()

        # Recherche hybride (expérimental) : vecteur sparse BM25, sur les
        # mêmes textes (contexte + texte) que le vecteur dense ci-dessus.
        # indices/values (pas l'objet SparseVector de qdrant_client
        # directement) pour rester sérialisable en JSON entre Service 3 et
        # Service 4 — reconstruit en SparseVector côté Service 4 au moment
        # de construire le PointStruct.
        if self.activer_recherche_hybride:
            vecteurs_sparses = self.modele_sparse.embed(textes)
            for segment, vecteur_sparse in zip(segments_a_vectoriser, vecteurs_sparses):
                segment.embedding_sparse = {
                    "indices": vecteur_sparse.indices.tolist(),
                    "values": vecteur_sparse.values.tolist(),
                }

        print(
            "Vectorisation terminée :",
            len(segments_a_vectoriser),
            "segment(s) vectorisé(s)."
        )

        nombre_segments_vides = len(segments) - len(segments_a_vectoriser)

        if nombre_segments_vides > 0:
            print("Segments ignorés car texte vide :", nombre_segments_vides)

        # On retourne les segments vectorisés.
        return segments

    def vectoriser_document(self, document):
        """
        Cette méthode vectorise tous les segments d'un document complet 

        Entrée :
        - document : objet contenant une liste document.segments.

        Traitement :
        - applique la méthode vectoriser_segments à tous les segments
        du document.

        """

        if document is None:
            return None

        # On vectorise tous les segments présents dans document.segments.
        self.vectoriser_segments(document.segments)

        return document