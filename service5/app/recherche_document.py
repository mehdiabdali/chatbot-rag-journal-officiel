import math
import re

from qdrant_client import QdrantClient
from qdrant_client.models import (
    Filter,
    FieldCondition,
    MatchValue,
    MatchText,
    Prefetch,
    RrfQuery,
    Rrf,
    SparseVector,
)
from sentence_transformers import SentenceTransformer, CrossEncoder

from config import (
    MODELE_EMBEDDING,
    COLLECTION_QDRANT,
    QDRANT_HOST,
    QDRANT_PORT,
    SCORE_MINIMUM,
    NOMBRE_CANDIDATS,
    NOMBRE_MAX_RESULTATS,
    ACTIVER_RERANKING,
    MODELE_RERANKER,
    NOMBRE_CANDIDATS_RERANK,
    POIDS_RERANKER,
    SEUIL_RERANKER,
    ACTIVER_RECHERCHE_HYBRIDE,
    MODELE_SPARSE,
    NOM_VECTEUR_SPARSE,
    RRF_K,
)
try:
    from .extracteur_references import ExtracteurReferences
except ImportError:
    from extracteur_references import ExtracteurReferences


class RechercheDocument:
    """
    Service 5 : Recherche / Retrieval (Qdrant serveur).

    Cette classe contient la logique principale de recherche dans Qdrant.

    Rôle du Service 5 dans le pipeline RAG :
    - recevoir une question utilisateur ;
    - transformer cette question en embedding ;
    - interroger Qdrant avec cet embedding ;
    - récupérer les segments les plus proches ;
    - appliquer les filtres éventuels ;
    - appliquer un score minimum ;
    - retourner les textes et les métadonnées des meilleures sources.

    Le Service 5 ne génère pas la réponse finale.
    Il prépare seulement le contexte qui sera envoyé au Service 6.

    Important :
    Qdrant contient les segments déjà vectorisés par les services précédents.
    Pour que la recherche fonctionne bien, le modèle d'embedding utilisé ici
    doit être le même que celui utilisé dans le Service 3.

    """

    # Candidats qui court-circuitent le reranker : référence exacte
    # (décret/arrêté/titre foncier...) ou numero_acte_exact, via un champ
    # structuré ou une référence retrouvée telle quelle (voir rechercher(),
    # sections 2-3). Un cross-encoder n'a rien de pertinent à juger
    # sémantiquement sur ces cas (ex. "décret n° 2009-364" a peu de contenu
    # sémantique face au texte de l'article) et les avait déjà fait chuter
    # à tort lors d'une tentative précédente de reranking (numero_acte_exact
    # écrasé près de zéro) — voir memoire "service5-reranker-future-guardrails".
    #
    # Marqué par un champ dédié res["bypass_reranker"] = True posé à chaque
    # endroit où un candidat est identifié comme tel, plutôt que de comparer
    # la chaîne type_recherche à une liste de valeurs attendues :
    # type_recherche est un simple libellé d'affichage/debug qui peut être
    # réécrit quand un même candidat est aussi trouvé par une autre voie
    # (ex. "hybride_rrf + reference_exacte", "vectorielle + mots_cles") — un
    # bypass basé sur ce libellé ne se déclenchait donc plus dès qu'une
    # référence exacte était AUSSI trouvée par la recherche primaire, qui
    # est le cas fréquent, pas un cas limite (bug trouvé et corrigé lors de
    # l'audit backend du 2026-07-16, voir memoire correspondante).

    # Tournures typiques des questions factuelles courtes ("quel est le
    # nom du président ?", "qui est le ministre ?"...) : le passage qui
    # contient la vraie réponse est souvent trop court/pauvre
    # sémantiquement pour qu'un cross-encoder le préfère à un passage plus
    # riche en texte mais hors sujet. On les détecte par tournure plutôt
    # que par simple longueur de question.
    PATTERN_QUESTION_FACTUELLE_COURTE = re.compile(
        r"\b("
        r"qui est|qui sont|qui a ete|qui a été|"
        r"quel est le nom|quelle est le nom|quel est son nom|comment s'appelle|"
        r"quel numero|quel est le numero|quel numéro|quel est le numéro|"
        r"quelle est la date"
        r")\b",
        re.IGNORECASE,
    )

    # Le pattern ci-dessus ne suffit pas seul : "qui est" matche aussi des
    # questions longues et sémantiquement riches comme "Qui est chargé de
    # l'exécution du décret portant prorogation des délégations spéciales
    # de la commune de Sibassor ?" — un phrasé très fréquent dans le corpus
    # (clause d'exécution de tout décret), qui se retrouvait alors privé de
    # reranking à tort (faux positifs g0045/g0119/g0171 root-causés le
    # 2026-07-29 via le diagnostic pipeline complet des questions qui ne
    # marchent pas). Le garde-fou vise les questions factuelles COURTES ;
    # on vérifie donc aussi la longueur réelle. Seuil mesuré sur les cas :
    # les vraies factuelles courtes font 6 à 11 mots ("qui est le président
    # de la République ?" = 7), les faux positifs 17 mots et plus.
    NOMBRE_MOTS_MAX_QUESTION_FACTUELLE_COURTE = 12

    # Longueur max du titre_document inclus dans le contexte donné au
    # reranker (voir construire_contexte_reranking) — même valeur que
    # LONGUEUR_MAX_TITRE_CONTEXTE côté service-3/vectorisation_document.py,
    # pour reconstruire exactement le même préfixe que celui déjà utilisé
    # pour l'embedding dense.
    LONGUEUR_MAX_TITRE_CONTEXTE = 300

    # Valeurs par défaut posées par convertir_resultat() quand le payload
    # n'a pas ces champs : à exclure du contexte reranker (sinon on lui
    # donnerait littéralement le texte "Titre inconnu"/"Section inconnue").
    TITRE_DOCUMENT_INCONNU = "Titre inconnu"
    TITRE_SECTION_INCONNU = "Section inconnue"

    # Plage de départage (voir departager_bypass_par_document et
    # departager_bypass_entre_documents) : quand des chunks
    # bypass_reranker=True (numero_acte_exact, reference_exacte) sont à
    # égalité de score plancher (1.0 ou 0.95), on ne veut PAS remplacer ce
    # plancher par le score cross-encoder brut — seulement les départager
    # dans une plage étroite sous ce plancher, pour ne jamais faire passer
    # un candidat bypassé sous un candidat non bypassé qu'il battait déjà.
    #
    # Budget TOTAL partagé par les deux niveaux de départage depuis le
    # 2026-07-29 : le niveau intra-document (ordre des chunks d'un même
    # document) et le niveau entre-documents (ordre des documents ex-aequo
    # au même plancher) utilisent chacun la moitié de cette plage, pour que
    # la déviation cumulée sous le plancher ne dépasse jamais EPSILON —
    # même garantie qu'avant l'ajout du second niveau.
    EPSILON_DEPARTAGE_BYPASS = 0.02

    def __init__(
        self,
        host=QDRANT_HOST,
        port=QDRANT_PORT,
        collection_name=COLLECTION_QDRANT,
        modele=MODELE_EMBEDDING,
        score_minimum=SCORE_MINIMUM,
        nombre_candidats=NOMBRE_CANDIDATS,
        nombre_max_resultats=NOMBRE_MAX_RESULTATS,
        activer_reranking=ACTIVER_RERANKING,
        modele_reranker=MODELE_RERANKER,
        nombre_candidats_rerank=NOMBRE_CANDIDATS_RERANK,
        poids_reranker=POIDS_RERANKER,
        seuil_reranker=SEUIL_RERANKER,
        activer_recherche_hybride=ACTIVER_RECHERCHE_HYBRIDE,
        modele_sparse=MODELE_SPARSE,
        nom_vecteur_sparse=NOM_VECTEUR_SPARSE,
        rrf_k=RRF_K,
    ):
        self.collection_name = collection_name
        self.modele_nom = modele
        self.score_minimum = score_minimum
        self.nombre_candidats = nombre_candidats
        self.nombre_max_resultats = nombre_max_resultats

        self.activer_reranking = activer_reranking
        self.modele_reranker_nom = modele_reranker
        self.nombre_candidats_rerank = nombre_candidats_rerank
        self.poids_reranker = poids_reranker
        self.seuil_reranker = seuil_reranker

        # Recherche hybride (expérimental, branche test) : vecteur sparse
        # BM25 fusionné nativement avec le vecteur dense côté Qdrant
        # (Fusion.RRF), à la place du scoring mots-clés fait à la main
        # (recherche_par_mots_cles) — voir config.py pour le contexte.
        # Nécessite que self.collection_name pointe vers une collection qui
        # a effectivement un vecteur sparse nommé nom_vecteur_sparse (voir
        # scripts/migrer_hybride.py) : sur jo_segments (non migré), ce flag
        # doit rester désactivé sous peine d'erreur Qdrant.
        self.activer_recherche_hybride = activer_recherche_hybride
        self.modele_sparse_nom = modele_sparse
        self.nom_vecteur_sparse = nom_vecteur_sparse
        self.rrf_k = rrf_k

        # Connexion à Qdrant serveur.
        self.client = QdrantClient(host=host, port=port)

        # Le modèle d'embedding n'est pas chargé directement ici.
        # Il sera chargé au démarrage de FastAPI ou au premier besoin.
        self.modele = None

        # Le reranker non plus : uniquement si ACTIVER_RERANKING est actif
        # et qu'une question l'utilise vraiment (voir charger_reranker_si_necessaire).
        self.reranker = None

        # Le modèle sparse non plus : uniquement si activer_recherche_hybride
        # est actif (voir charger_modele_sparse_si_necessaire).
        self.modele_sparse = None

        # Extraction des références juridiques/administratives (décrets,
        # arrêtés, titres fonciers, ...) : logique texte pure, séparée ici
        # car elle ne dépend ni de Qdrant ni du modèle d'embedding.
        self.extracteur = ExtracteurReferences()

    def obtenir_valeurs_distinctes(self, champ, limite=1500):
        """
        Renvoie les valeurs distinctes d'un champ payload, via l'API facet
        de Qdrant (comptage par valeur, sans avoir à parcourir toute la
        collection nous-mêmes).

        Sert à alimenter des menus déroulants côté front/widget plutôt que
        des champs texte libre : évite qu'un filtre tapé à la main (typo,
        valeur inexistante) fasse silencieusement disparaître les résultats
        (voir le bug corrigé plus tôt sur le filtre "resultats" None vs []).
        """
        reponse = self.client.facet(
            collection_name=self.collection_name,
            key=champ,
            limit=limite,
        )
        return sorted(hit.value for hit in reponse.hits if hit.value)

    def chemin_minio_existe(self, chemin_minio):
        """
        Vérifie qu'au moins un segment indexé référence exactement ce
        chemin_minio.

        Utilisé par la gateway (voir /api/documents/existe) avant de servir
        un PDF depuis MinIO sur GET /api/documents/{chemin_objet} : le
        chemin demandé vient tel quel du client, donc sans ce contrôle
        n'importe quel objet du bucket serait accessible par simple
        connaissance/devinette de sa clé, pas seulement les documents
        réellement indexés/cités par une recherche.
        """
        # exact=True : un comptage approximatif s'est avéré retourner 0 de
        # façon peu fiable sur ce champ (vérifié manuellement) tant que la
        # collection n'a pas eu le temps d'optimiser ses segments — un faux
        # négatif ici bloquerait à tort un PDF légitime. Un COUNT exact sur
        # un champ indexé (voir chemin_minio dans service-4-indexation)
        # reste rapide.
        resultat = self.client.count(
            collection_name=self.collection_name,
            count_filter=Filter(
                must=[FieldCondition(key="chemin_minio", match=MatchValue(value=chemin_minio))]
            ),
            exact=True,
        )
        return resultat.count > 0

    def charger_modele_si_necessaire(self):
        """
        Charge le modèle d'embedding seulement quand on en a besoin.
            Avantage :
            - FastAPI démarre tout de suite ;
            - Swagger /docs devient accessible ;
            - le modèle Hugging Face est chargé seulement lors du premier /api/search.
            """
        if self.modele is None:
            print("Chargement du modèle d'embedding :", self.modele_nom, flush=True)
            self.modele = SentenceTransformer(self.modele_nom)
            print("Modèle d'embedding chargé.", flush=True)

    def charger_reranker_si_necessaire(self):
        """
        Charge le cross-encoder de reranking seulement quand on en a
        vraiment besoin (même logique que charger_modele_si_necessaire :
        démarrage rapide, chargement au premier usage réel).
        """
        if self.reranker is None:
            print("Chargement du modèle de reranking :", self.modele_reranker_nom, flush=True)
            self.reranker = CrossEncoder(self.modele_reranker_nom)
            print("Modèle de reranking chargé.", flush=True)

    def charger_modele_sparse_si_necessaire(self):
        """
        Charge le modèle sparse BM25 (fastembed) seulement quand on en a
        besoin — même logique que pour l'embedding dense et le reranker.
        """
        if self.modele_sparse is None:
            from fastembed import SparseTextEmbedding

            print("Chargement du modèle sparse :", self.modele_sparse_nom, flush=True)
            self.modele_sparse = SparseTextEmbedding(
                model_name=self.modele_sparse_nom, language="french"
            )
            print("Modèle sparse chargé.", flush=True)

    def vectoriser_question_sparse(self, question):
        """
        Transforme la question en vecteur sparse BM25 (mêmes tokens/poids
        de fréquence que ceux calculés côté indexation, voir
        scripts/migrer_hybride.py) — la pondération IDF, elle, est
        recalculée par Qdrant à partir des vraies statistiques du corpus
        indexé (Modifier.IDF sur le champ sparse), pas figée ici.
        """
        self.charger_modele_sparse_si_necessaire()
        vecteur = next(self.modele_sparse.embed([question]))
        return SparseVector(
            indices=vecteur.indices.tolist(),
            values=vecteur.values.tolist(),
        )

    def vectoriser_question(self, question):
        """
        Transforme la question utilisateur en embedding.
        Sortie :
        - liste de nombres représentant le sens de la question.

        Ce vecteur est ensuite envoyé à Qdrant pour chercher les segments
        les plus proches sémantiquement.

        Important :
        normalize_embeddings=True normalise les vecteurs.
        Cela rend la comparaison de similarité plus stable, surtout avec
        une distance de type cosinus.
        
        """
        
        if question is None or question.strip() == "":
            raise ValueError("La question ne peut pas être vide.")

        self.charger_modele_si_necessaire()

        # Ce modèle d'embedding s'est révélé étonnamment sensible à la
        # ponctuation finale : "qui est le président" et "qui est le
        # président ?" ne donnent PAS le même vecteur (similarité cosinus
        # mesurée à seulement ~0.66, score de recherche divisé par presque
        # deux rien qu'à cause du "?"). Comme on ne peut pas compter sur les
        # utilisateurs pour ne jamais taper de "?"/"!"/"." en fin de
        # question, on la retire ici, au moment de vectoriser, plutôt que de
        # essayer de l'empêcher en amont (question tapée par l'utilisateur,
        # ou reformulée par le LLM correcteur) : ce point est le seul par
        # lequel passe toute question avant recherche vectorielle, quel que
        # soit son origine.
        question_pour_vecteur = re.sub(r"[?!.]+\s*$", "", question).strip()
        if question_pour_vecteur == "":
            question_pour_vecteur = question

        # On transforme la question en vecteur.
        #le resultat est d'abord un objet numpy
        embedding = self.modele.encode(
            question_pour_vecteur,
            normalize_embeddings=True,
            show_progress_bar=False
        )

        # Qdrant attend une liste Python simple.
        return embedding.tolist()

    def recuperer_valeur_payload(self, payload, cle, valeur_defaut=None):
        """
        Récupère une valeur dans le payload Qdrant.

        Si la clé n'existe pas, on renvoie une valeur par défaut.
        """

        if payload is None:
            return valeur_defaut

        return payload.get(cle, valeur_defaut)

    def convertir_resultat(self, resultat):
        """
        Transforme un résultat Qdrant en dictionnaire simple.

        Cette méthode extrait les champs utiles du payload pour construire
        une source exploitable par le Service 6.

        C'est ici qu'on choisit les métadonnées renvoyées au reste du pipeline.
        """

        # On récupère les métadonnées du segment.
        # Si le payload est vide, on met {} pour éviter une erreur.
        payload = resultat.payload or {}

        return {
            "score": getattr(resultat, "score", None),
            "chunk_id": self.recuperer_valeur_payload(payload, "chunk_id"),
            "document_id": self.recuperer_valeur_payload(payload, "document_id"),
            "titre_document": self.recuperer_valeur_payload(
                payload,
                "titre_document",
                "Titre inconnu"
            ),
            # type_acte a remplacé type_document dans le payload (les deux
            # étaient des doublons stricts) — on lit type_acte en priorité,
            # avec repli sur type_document pour rester compatible avec les
            # collections Qdrant indexées avant ce changement.
            "type_document": (
                self.recuperer_valeur_payload(payload, "type_acte")
                or self.recuperer_valeur_payload(payload, "type_document")
                or "Type inconnu"
            ),
            "type_acte": self.recuperer_valeur_payload(payload, "type_acte"),
            "numero_jo": self.recuperer_valeur_payload(payload, "numero_jo"),
            "date_publication": self.recuperer_valeur_payload(payload, "date_publication"),
            "service_emetteur": self.recuperer_valeur_payload(payload, "service_emetteur"),
            "page_debut": self.recuperer_valeur_payload(payload, "page_debut"),
            "page_fin": self.recuperer_valeur_payload(payload, "page_fin"),
            "titre_section": self.recuperer_valeur_payload(
                payload,
                "titre_section",
                "Section inconnue"
            ),
            "ordre": self.recuperer_valeur_payload(payload, "ordre"),
            "nombre_mots": self.recuperer_valeur_payload(payload, "nombre_mots"),
            "texte": self.recuperer_valeur_payload(payload, "texte", ""),
            "chemin_minio": self.recuperer_valeur_payload(payload, "chemin_minio"),
        }

    def filtrer_resultats_utiles(self, resultats, top_k):
        """
        Garde seulement les résultats vraiment pertinents.

        Conditions :
        - le résultat doit contenir du texte ;
        - le score doit être supérieur ou égal au score minimum ;
        - les résultats sont triés du meilleur score au moins bon, et à score
          strictement égal, du plus récent au plus ancien (date_publication) ;
        - on garde seulement top_k résultats maximum.

        Important :
        top_k = 3 veut dire 3 sources maximum.
        Le système peut donc retourner 0, 1, 2 ou 3 sources.

        Pourquoi départager par date à score égal :
        des mots très génériques et présents dans presque tous les documents
        (ex : "président", "république", boilerplate de signature de tout
        texte normatif) produisent de vraies égalités de score (plafond
        mots-clés atteint par de nombreux documents à la fois), pas de
        simples quasi-égalités. Sans ce départage, l'ordre entre documents
        à égalité parfaite dépend de l'ordre de renvoi de Qdrant, arbitraire
        vis-à-vis de la date — ce qui peut faire remonter un vieux document
        alors qu'un document plus récent, tout aussi pertinent selon le
        score, existe déjà dans le corpus (constaté sur "qui est le
        président de la République ?", qui ne renvoyait que des décrets
        2009-2023 malgré des décrets 2024-2026 présents et tout aussi bien
        notés). Ce départage ne change jamais le classement entre deux
        scores réellement différents.
        """

        if resultats is None or len(resultats) == 0:
            return []

        resultats_utiles = []

        for resultat in resultats:
            texte = resultat.get("texte", "")
            score = resultat.get("score", 0)

            if texte is None:
                texte = ""

            try:
                score = float(score)
            except Exception:
                score = 0

            # On garde seulement les résultats avec texte
            # et avec un score assez élevé.
            if texte.strip() != "" and score >= self.score_minimum:
                resultats_utiles.append(resultat)

        # On trie du score le plus fort au score le plus faible, et à score
        # égal, de la date de publication la plus récente à la plus
        # ancienne (chaîne ISO "AAAA-MM-JJ" : l'ordre alphabétique
        # correspond à l'ordre chronologique). Une date absente est traitée
        # comme la plus ancienne possible.
        resultats_utiles = sorted(
            resultats_utiles,
            key=lambda resultat: (
                float(resultat.get("score", 0)),
                str(resultat.get("date_publication") or ""),
            ),
            reverse=True
        )

        # On retourne maximum top_k résultats.
        return resultats_utiles[:top_k]

    def construire_filtre(self, filtres):
        """
        Construit un filtre Qdrant à partir d'un dictionnaire 

        Exemple :
        filtres = {"type_acte": "décret", "numero_jo": "2024-15"}
        => ne cherche que parmi les décrets du JO n° 2024-15.

        Les champs filtrables doivent avoir un index de payload
        (créé par le Service 4 à l'indexation).

        Résultat :
        Qdrant cherchera seulement dans les points dont le payload contient
        ces valeurs.

        """
        if not filtres:
            return None

        conditions = []
        for cle, valeur in filtres.items():
            if valeur is None or valeur == "":
                continue
            conditions.append(
                FieldCondition(key=cle, match=MatchValue(value=valeur))
            )

        if not conditions:
            return None

        return Filter(must=conditions)

    def _etendre_filtre(self, filtre_qdrant, conditions):
        """
        Combine des conditions supplémentaires avec un filtre Qdrant déjà
        construit (voir construire_filtre, à partir des filtres utilisateur)
        — factorise un pattern répété à plusieurs endroits (recherche par
        référence, par mots-clés, par numero_acte exact).
        """
        if filtre_qdrant:
            return Filter(must=list(filtre_qdrant.must) + list(conditions))
        return Filter(must=list(conditions))

    def recherche_vectorielle(self, vecteur, filtre_qdrant, limite):
        """
        Lance la recherche vectorielle dans Qdrant.

        Entrée :
        - vecteur : embedding de la question utilisateur ;
        - filtre_qdrant : filtre optionnel sur les métadonnées ;
        - limite : nombre de candidats à récupérer.

        Sortie :
        - liste de points Qdrant les plus proches du vecteur de la question.

        Le score renvoyé par Qdrant représente la proximité entre :
        - l'embedding de la question ;
        - les embeddings des chunks indexés.

        """
        try:
            return self.client.search(
                collection_name=self.collection_name,
                query_vector=vecteur,
                query_filter=filtre_qdrant,
                limit=limite,
                with_payload=True,
            )
        except AttributeError:
            reponse = self.client.query_points(
                collection_name=self.collection_name,
                query=vecteur,
                query_filter=filtre_qdrant,
                limit=limite,
                with_payload=True,
            )
            return reponse.points

    def recherche_hybride(self, vecteur_dense, vecteur_sparse, filtre_qdrant, limite):
        """
        Recherche hybride native Qdrant (expérimental, branche test) :
        fusionne un pool de candidats vectoriels (dense, sens général) et un
        pool de candidats sparse BM25 (mots-clés, avec vraie pondération
        IDF côté Qdrant) via Rrf (Reciprocal Rank Fusion), constante k
        réglable via self.rrf_k (voir RRF_K dans config.py).

        Remplace, quand ACTIVER_RECHERCHE_HYBRIDE est actif, l'appel
        combiné recherche_vectorielle() + recherche_par_mots_cles() : RRF
        combine des RANGS, pas des scores bruts, donc pas besoin des seuils
        / boosts réglés à la main pour l'ancien scoring mots-clés
        (SEUIL_MOTS_CLES_SEULS, BOOST_MOTS_CLES) — ce mécanisme-là reste
        inchangé et continue de s'appliquer normalement quand ce flag est
        désactivé (comportement par défaut, voir config.py).

        Nécessite une collection avec un vecteur sparse nommé
        self.nom_vecteur_sparse (voir scripts/migrer_hybride.py) : plante
        sur jo_segments non migré, d'où le flag désactivé par défaut.
        """
        resultat = self.client.query_points(
            collection_name=self.collection_name,
            prefetch=[
                Prefetch(query=vecteur_dense, using="", limit=limite, filter=filtre_qdrant),
                Prefetch(
                    query=vecteur_sparse,
                    using=self.nom_vecteur_sparse,
                    limit=limite,
                    filter=filtre_qdrant,
                ),
            ],
            query=RrfQuery(rrf=Rrf(k=self.rrf_k)),
            limit=limite,
            query_filter=filtre_qdrant,
            with_payload=True,
        )
        return resultat.points

    def recherche_par_references(self, question, filtre_qdrant, limite):
        """
        Recherche complémentaire basée sur les références exactes détectées.

        Cette recherche est utile pour les questions contenant :
        - un numéro de décret ;
        - un numéro d'arrêté ;
        - un numéro de loi ;
        - un numéro de titre foncier ;
        - une réquisition ;
        - un marché ;
        - un récépissé ;
        - un avis de perte.

        Elle ne remplace pas la recherche vectorielle.
        Elle ajoute seulement un boost lorsque la question contient une référence
        précise qui peut être retrouvée dans le texte ou le titre du document.
        """

        references = self.extracteur.extraire_references_question(question)
        variantes = self.extracteur.construire_variantes_references(references)

        if not variantes:
            return {}

        correspondances = {}

        def construire_filtre_reference(champ, valeur):
            """
            Construit un filtre Qdrant pour chercher une référence
            dans un champ texte.
            """

            cond = FieldCondition(key=champ, match=MatchText(text=valeur))
            return self._etendre_filtre(filtre_qdrant, [cond])

        def ajouter_point(point, score):
            """
            Ajoute un point trouvé grâce à une référence exacte.

            Si le même point est trouvé plusieurs fois, on garde le meilleur score.
            """
            key = str(point.id)

            if key not in correspondances:
                correspondances[key] = {
                    "point": point,
                    "idf_score": score
                }
            else:
                correspondances[key]["idf_score"] = max(
                    correspondances[key]["idf_score"],
                    score
                )

        for variante in variantes:
            # On cherche la référence dans le titre du document.
            # Le score est fort car le titre est souvent très représentatif.
            filtre_titre = construire_filtre_reference("titre_document", variante)
            for point in self._scroll_filtre(filtre_titre, limite):
                ajouter_point(point, 1.0)

            # On cherche aussi dans le texte complet du segment.
            filtre_texte = construire_filtre_reference("texte", variante)
            for point in self._scroll_filtre(filtre_texte, limite):
                ajouter_point(point, 0.95)

        return correspondances

    def _scroll_filtre(self, filtre, limite):
        """
        Utilise la méthode scroll de Qdrant pour récupérer des points
        correspondant à un filtre.

        Cette méthode est utilisée pour la recherche par mots-clés.

        """
        try:
            pts, _ = self.client.scroll(
                collection_name=self.collection_name,
                scroll_filter=filtre,
                limit=limite,
                with_payload=True,
                with_vectors=False,
            )
            return pts
        except Exception as erreur:
            # Utilisée par plusieurs voies de recherche complémentaires
            # (mots-clés, références, numero_acte_exact) : une vraie panne
            # Qdrant ici ne doit pas faire échouer toute la requête (les
            # autres voies peuvent encore aboutir), mais elle ne doit pas
            # non plus disparaître sans trace — avant, cette exception était
            # avalée silencieusement.
            print("Erreur Qdrant dans _scroll_filtre (résultat ignoré) :", erreur)
            return []

    def _scroll_filtre_complet(self, filtre, taille_page=250):
        """
        Comme _scroll_filtre, mais suit la pagination Qdrant
        (next_page_offset) jusqu'à épuisement au lieu de s'arrêter à une
        seule page — réservé aux filtres structurés bon marché (numero_acte
        exact) où tronquer arbitrairement le nombre de chunks risquerait de
        perdre le bon chunk avant même que appliquer_reranking/
        departager_bypass_par_document puissent agir dessus.

        Root-causé le 2026-07-23 sur g0022/g0024 (grand_echantillon_qui_ne_marchent_pas.json) :
        l'ancienne limite fixe de 10 coupait le pool de candidats
        numero_acte_exact avant d'atteindre le bon chunk, parfois avant
        même que le bon document n'y soit en entier (voir CLAUDE.md).
        """
        tous_les_points = []
        offset = None
        try:
            while True:
                pts, next_offset = self.client.scroll(
                    collection_name=self.collection_name,
                    scroll_filter=filtre,
                    limit=taille_page,
                    offset=offset,
                    with_payload=True,
                    with_vectors=False,
                )
                tous_les_points.extend(pts)
                if not next_offset:
                    break
                offset = next_offset
            return tous_les_points
        except Exception as erreur:
            print("Erreur Qdrant dans _scroll_filtre_complet (résultat ignoré) :", erreur)
            return tous_les_points

    def recherche_par_mots_cles(self, question, filtre_qdrant, limite):
        """
        Recherche hybride en trois phases, du plus précis au moins précis.

        Phase 1 :
        - tous les mots-clés doivent être présents dans le même champ.
        - score keyword fort : 1.0.

        Phase 2 :
        - tous les mots-clés sauf un doivent être présents.
        - score keyword proportionnel.

        Phase 3 :
        - recherche mot par mot dans le titre et le texte.
        - score plus faible, accumulé progressivement.

        Retourne un dico 
        """

        mots = self.extracteur.extraire_mots_cles(question)
        if not mots:
            return {}

        nb = len(mots)
        et_scores = {}   # key -> meilleur score ET (non cumulable)
        ou_scores = {}   # key -> score OU accumulé
        points = {}      # key -> Record

        def f_un(champ, mot):
            """
            Construit un filtre Qdrant pour chercher un mot dans un champ.

            """
            cond = FieldCondition(key=champ, match=MatchText(text=mot))
            return self._etendre_filtre(filtre_qdrant, [cond])

        def f_et(champ, *liste):
            """
            Construit un filtre Qdrant où tous les mots doivent être présents.
            """
            conds = [FieldCondition(key=champ, match=MatchText(text=m)) for m in liste]
            return self._etendre_filtre(filtre_qdrant, conds)

        def maj_et(p, score):
            """
            Met à jour le score d'un point trouvé par une recherche ET.

            Si le point est trouvé plusieurs fois, on garde le meilleur score.
            """
            key = str(p.id)
            points[key] = p
            if key not in et_scores or score > et_scores[key]:
                et_scores[key] = score

        def maj_ou(p, delta):
            """
            Met à jour le score d'un point trouvé par une recherche OU.

            Ici, les scores peuvent s'accumuler car plusieurs mots différents
            peuvent apparaître dans le même document.

            """
            key = str(p.id)
            points[key] = p
            ou_scores[key] = ou_scores.get(key, 0.0) + delta

        # Phase 1 : ET complet → score = 1.0
        #recherche avec tous les mots-clés.
        if nb >= 2:
            for p in self._scroll_filtre(f_et("texte", *mots), limite):
                maj_et(p, 1.0)
            for p in self._scroll_filtre(f_et("titre_document", *mots), limite):
                maj_et(p, 1.0)

        # Phase 2 : ET avec N-1 mots → score = (N-1)/N
        #recherche avec N-1 mots-clés.
        if nb >= 3:
            for i in range(nb):
                sous = [m for j, m in enumerate(mots) if j != i]
                s = (nb - 1) / nb
                for p in self._scroll_filtre(f_et("texte", *sous), limite):
                    maj_et(p, s)
                for p in self._scroll_filtre(f_et("titre_document", *sous), limite):
                    maj_et(p, s)

        # Phase 3 : OU individuel — titre (delta 0.4/N) et texte (delta 0.1/N)
        #recherche mot par mot.
        for mot in mots:
            for p in self._scroll_filtre(f_un("titre_document", mot), limite):
                maj_ou(p, 0.4 / nb)
            for p in self._scroll_filtre(f_un("texte", mot), min(limite, 30)):
                maj_ou(p, 0.1 / nb)

        # Score final : max(ET, OU) — le ET domine toujours si trouvé
        correspondances = {}
        for key, point in points.items():
            score = max(et_scores.get(key, 0.0), ou_scores.get(key, 0.0))
            correspondances[key] = {"point": point, "idf_score": score}

        return correspondances

    def est_question_factuelle_courte(self, question):
        """
        Détecte les questions factuelles courtes ("quel est le nom du
        président ?", "qui est le ministre ?"...) pour lesquelles le
        reranking est désactivé (garde-fou 3, voir
        PATTERN_QUESTION_FACTUELLE_COURTE plus haut).

        Deux conditions cumulatives : la tournure (pattern) ET une longueur
        réellement courte (voir NOMBRE_MOTS_MAX_QUESTION_FACTUELLE_COURTE) —
        une question longue qui commence par "qui est chargé de..." a assez
        de matière sémantique pour que le reranker la juge correctement.
        """
        if not question:
            return False
        if len(question.split()) > self.NOMBRE_MOTS_MAX_QUESTION_FACTUELLE_COURTE:
            return False
        return bool(self.PATTERN_QUESTION_FACTUELLE_COURTE.search(question))

    def construire_contexte_reranking(self, res):
        """
        Reconstruit le même préfixe "titre_document — titre_section" que
        celui déjà utilisé pour l'embedding dense côté service-3 (voir
        construire_contexte dans vectorisation_document.py), pour le
        donner en plus au reranker.

        Pourquoi : le reranker (voir appliquer_reranking) ne recevait
        jusque-là que le texte brut du chunk. Or beaucoup de chunks sont
        des clauses génériques qui ne mentionnent jamais le sujet réel du
        document (nom d'une société, d'un programme...) — cette info est
        seulement dans titre_document/titre_section. La recherche dense en
        tient déjà compte (embedding calculé sur contexte+texte), mais le
        reranker jugeait uniquement le texte nu, sans savoir à quel
        document/article il appartient. Cas trouvé le 2026-07-22 (q39/q40,
        questions_qui_ne_marchent_pas.json) : pour "quelle est la durée de
        la société SENTER S.A", un chunk hors sujet du même document
        (Art. 32, conservation des archives) qui répète par coïncidence
        "durée"/"société"/"SENTER S.A." dans son texte brut battait le bon
        chunk (Art. 5, durée de la société), qui ne répète pas ce nom.

        Ne modifie ni le texte stocké/affiché, ni l'embedding dense déjà
        calculé — sert uniquement à construire les paires envoyées au
        cross-encoder.
        """
        titre_document = res.get("titre_document") or ""
        if titre_document == self.TITRE_DOCUMENT_INCONNU:
            titre_document = ""

        titre_section = res.get("titre_section") or ""
        if titre_section == self.TITRE_SECTION_INCONNU:
            titre_section = ""

        if len(titre_document) > self.LONGUEUR_MAX_TITRE_CONTEXTE:
            titre_document = titre_document[:self.LONGUEUR_MAX_TITRE_CONTEXTE].rsplit(" ", 1)[0]

        morceaux = [m for m in (titre_document, titre_section) if m]
        return " — ".join(morceaux)

    def texte_avec_contexte(self, res):
        """
        Texte envoyé au cross-encoder : contexte (titre_document — titre_section,
        voir construire_contexte_reranking) suivi du texte brut du chunk.
        Factorisé ici car utilisé à la fois par appliquer_reranking et
        departager_bypass_par_document.
        """
        contexte = self.construire_contexte_reranking(res)
        texte = res.get("texte", "")
        return f"{contexte}\n\n{texte}" if contexte else texte

    def appliquer_reranking(self, question, index):
        """
        Reranking cross-encoder des meilleurs candidats de l'index, avec
        les garde-fous décidés après les tentatives précédentes (voir
        memoire "service5-reranker-future-guardrails") :

        1. bypass total des candidats reference_exacte / numero_acte_exact
           (marqués res["bypass_reranker"] = True à leur création, voir plus
           haut) — jamais scorés par le reranker ;
        2. blend du score reranker avec le score de fusion existant, jamais
           un simple remplacement (POIDS_RERANKER) ;
        4. si le reranking rejette tous les candidats (meilleur score sous
           SEUIL_RERANKER), on revient au classement d'avant reranking
           plutôt que de renvoyer une réponse vide ;
        5. cette méthode ne touche pas aux candidats absents du pool —
           un mauvais résultat par manque de recall en amont n'est pas un
           bug du reranker.

        Modifie index en place.
        """
        candidats_eligibles = [
            res for res in index.values()
            if not res.get("bypass_reranker")
        ]

        # On ne reranke que les meilleurs candidats du score de fusion :
        # au-delà, ils n'ont de toute façon aucune chance de remonter dans
        # le top_k final.
        candidats_eligibles.sort(key=lambda r: float(r.get("score", 0)), reverse=True)
        candidats_a_reranker = candidats_eligibles[: self.nombre_candidats_rerank]

        if not candidats_a_reranker:
            return

        self.charger_reranker_si_necessaire()

        paires = [(question, self.texte_avec_contexte(res)) for res in candidats_a_reranker]
        scores_bruts = self.reranker.predict(paires)

        meilleur_score_apres = 0.0
        for res, score_brut in zip(candidats_a_reranker, scores_bruts):
            # Le cross-encoder renvoie un logit brut, pas une probabilité :
            # on le ramène entre 0 et 1 pour rester comparable au score de
            # fusion existant.
            score_reranker = 1.0 / (1.0 + math.exp(-float(score_brut)))
            score_fusion = float(res.get("score", 0))

            res["score_avant_reranking"] = score_fusion
            res["score_reranker"] = score_reranker

            # Garde-fou 2 : blend, jamais un remplacement pur — évite
            # qu'un candidat déjà fort en fusion soit écrasé à zéro par un
            # cross-encoder qui n'a pas assez de matière sémantique à
            # juger (le bug numero_acte_exact de la v1, ou le pattern
            # "nom du président" observé ensuite).
            score_blend = (
                self.poids_reranker * score_reranker
                + (1 - self.poids_reranker) * score_fusion
            )
            res["score"] = score_blend

            type_recherche_avant = res.get("type_recherche") or "vectorielle"
            res["type_recherche"] = f"{type_recherche_avant}+reranker"

            meilleur_score_apres = max(meilleur_score_apres, score_blend)

        # Garde-fou 4 : le reranker a rejeté tous les candidats plutôt que
        # d'en distinguer un bon (cas observé : réponse absente du pool
        # de candidats, ou question hors de portée sémantique du
        # cross-encoder) — on revient au classement d'avant reranking sur
        # ces candidats plutôt que de risquer une réponse vide.
        if meilleur_score_apres < self.seuil_reranker:
            for res in candidats_a_reranker:
                res["score"] = res["score_avant_reranking"]
                res["type_recherche"] = res["type_recherche"].replace(
                    "+reranker", "+reranker_rejete"
                )

    def departager_bypass_par_document(self, question, index):
        """
        Départage les candidats bypass_reranker=True (numero_acte_exact,
        reference_exacte) qui appartiennent au même document.

        Pourquoi : ces bypass posent un score plancher identique (1.0 ou
        0.95) à TOUS les chunks du document trouvé par numéro/référence
        exacte, et les excluent justement de appliquer_reranking (voir
        garde-fou 1 plus haut). Quand la question cite un numéro de
        décret/arrêté/loi ET porte sur un article précis à l'intérieur, le
        bon document est donc trouvé à coup sûr mais le bon chunk est
        choisi presque au hasard parmi tous les chunks à égalité de score
        (root-causé le 2026-07-22 sur grand_echantillon_qui_ne_marchent_pas.json :
        9/34 échecs venaient de ce mécanisme, la cause la plus fréquente).

        Design (voir CLAUDE.md) : reranker le cross-encoder UNIQUEMENT
        entre les chunks d'un même document bypassé — jamais contre des
        chunks d'un autre document, c'est justement ce qui avait fait
        chuter numero_acte_exact lors d'une tentative précédente (voir
        garde-fous 1/2 de appliquer_reranking) — et ne faire varier leur
        score que dans une plage étroite (EPSILON_DEPARTAGE_BYPASS) sous
        leur score plancher commun. Ça change seulement l'ordre RELATIF
        entre chunks du même document bypassé, jamais le rang du document
        face aux autres candidats.

        Contrairement à appliquer_reranking, ce départage ne saute jamais
        les questions factuelles courtes (garde-fou 3) : il ne compare
        jamais deux documents différents entre eux, donc le problème qui
        avait motivé ce garde-fou (un passage-réponse court perdant face à
        un passage plus riche mais hors sujet) ne s'applique pas ici.

        Modifie index en place.
        """
        candidats_bypass = [res for res in index.values() if res.get("bypass_reranker")]
        if not candidats_bypass:
            return

        par_groupe = {}
        for res in candidats_bypass:
            # Repli sur chunk_id si document_id est absent : évite de fondre
            # ensemble des chunks sans rapport sous une même clé None.
            cle = res.get("document_id") or res.get("chunk_id")
            par_groupe.setdefault(cle, []).append(res)

        groupes_a_departager = [g for g in par_groupe.values() if len(g) > 1]
        if not groupes_a_departager:
            return

        self.charger_reranker_si_necessaire()

        for groupe in groupes_a_departager:
            score_plancher = max(float(res.get("score", 0)) for res in groupe)

            paires = [(question, self.texte_avec_contexte(res)) for res in groupe]
            scores_bruts = self.reranker.predict(paires)
            scores_normalises = [1.0 / (1.0 + math.exp(-float(s))) for s in scores_bruts]

            # On ne garde que le RANG relatif des scores normalisés, pas
            # leur valeur : un cross-encoder qui n'a pas assez de matière
            # sémantique sur ces chunks courts ne doit décider que de
            # l'ordre, jamais écraser le score plancher lui-même.
            # Plage utilisée : la MOITIÉ de EPSILON_DEPARTAGE_BYPASS —
            # l'autre moitié est réservée au départage entre documents
            # ex-aequo (voir departager_bypass_entre_documents), pour que
            # la déviation cumulée reste bornée par EPSILON.
            n = len(groupe)
            ordre = sorted(range(n), key=lambda i: scores_normalises[i], reverse=True)
            for rang, i in enumerate(ordre):
                res = groupe[i]
                penalite = (
                    (self.EPSILON_DEPARTAGE_BYPASS / 2) * (rang / (n - 1))
                    if n > 1
                    else 0.0
                )
                res["score_avant_departage_bypass"] = res.get("score")
                # Score cross-encoder mémorisé pour que le niveau
                # entre-documents puisse réutiliser celui du meilleur chunk
                # comme représentant du document, sans re-prédire.
                res["score_cross_encoder_bypass"] = scores_normalises[i]
                res["score"] = score_plancher - penalite
                type_recherche_avant = res.get("type_recherche") or ""
                res["type_recherche"] = f"{type_recherche_avant}+departage_bypass"

    def departager_bypass_entre_documents(self, question, index):
        """
        Second niveau de départage des candidats bypass_reranker=True :
        entre DOCUMENTS différents restés strictement ex-aequo au même
        score plancher (1.0 ou 0.95) après departager_bypass_par_document.

        Pourquoi : certaines références exactes matchent des dizaines de
        documents à la fois — root-causé le 2026-07-29 sur g0180
        (grand_echantillon_qui_ne_marchent_pas.json) : le TF n° 14.337/R
        apparaît dans 156 chunks issus de dizaines d'arrêtés de
        lotissement différents, tous à 0.95 pile. Le départage
        intra-document ne change pas l'ordre ENTRE ces documents, qui
        retombait alors sur date_publication — non-discriminante (95,7%
        de dates placeholder AAAA-01-01, voir mémoire
        date_publication_placeholder_quality) — donc un ordre arbitraire.

        Design, mêmes garde-fous que le niveau intra-document :
        - seuls les documents STRICTEMENT ex-aequo entre eux (égalité
          exacte du score de leur meilleur chunk bypassé) sont départagés ;
          un document bypassé sans ex-aequo n'est jamais déplacé ;
        - chaque document est représenté par son meilleur chunk (celui
          resté au plancher après le départage intra), scoré par le
          cross-encoder — score réutilisé s'il a déjà été calculé par le
          niveau intra (score_cross_encoder_bypass), prédit sinon
          (documents à chunk unique, jamais vus par le niveau intra) ;
        - le document entier est décalé EN BLOC (tous ses chunks du même
          groupe d'égalité, même pénalité) : l'ordre intra-document déjà
          établi est préservé tel quel ;
        - la pénalité de bloc utilise la moitié de
          EPSILON_DEPARTAGE_BYPASS (l'autre moitié est celle du niveau
          intra) : la déviation cumulée sous le plancher reste bornée par
          EPSILON, comme avant l'ajout de ce second niveau — un document
          bypassé ne peut toujours pas passer sous un candidat non
          bypassé qu'il battait déjà.

        Modifie index en place.
        """
        candidats_bypass = [res for res in index.values() if res.get("bypass_reranker")]
        if not candidats_bypass:
            return

        # Meilleur chunk bypassé de chaque document = son représentant.
        par_document = {}
        for res in candidats_bypass:
            cle = res.get("document_id") or res.get("chunk_id")
            groupe = par_document.setdefault(cle, {"chunks": [], "representant": None})
            groupe["chunks"].append(res)
            if groupe["representant"] is None or float(res.get("score", 0)) > float(
                groupe["representant"].get("score", 0)
            ):
                groupe["representant"] = res

        # Groupes d'égalité : documents dont le représentant a EXACTEMENT
        # le même score (les planchers sont des littéraux 1.0/0.95 posés
        # par le code, jamais des flottants calculés — l'égalité exacte
        # est donc fiable ici).
        par_plancher = {}
        for cle, groupe in par_document.items():
            plancher = float(groupe["representant"].get("score", 0))
            par_plancher.setdefault(plancher, []).append(groupe)

        groupes_ex_aequo = [g for g in par_plancher.values() if len(g) > 1]
        if not groupes_ex_aequo:
            return

        self.charger_reranker_si_necessaire()

        for documents in groupes_ex_aequo:
            # Score cross-encoder du représentant de chaque document :
            # réutilisé si le niveau intra l'a déjà calculé, prédit sinon.
            a_predire = [
                d for d in documents
                if d["representant"].get("score_cross_encoder_bypass") is None
            ]
            if a_predire:
                paires = [
                    (question, self.texte_avec_contexte(d["representant"]))
                    for d in a_predire
                ]
                scores_bruts = self.reranker.predict(paires)
                for d, score_brut in zip(a_predire, scores_bruts):
                    d["representant"]["score_cross_encoder_bypass"] = 1.0 / (
                        1.0 + math.exp(-float(score_brut))
                    )

            n = len(documents)
            ordre = sorted(
                range(n),
                key=lambda i: documents[i]["representant"]["score_cross_encoder_bypass"],
                reverse=True,
            )
            for rang, i in enumerate(ordre):
                penalite = (self.EPSILON_DEPARTAGE_BYPASS / 2) * (rang / (n - 1))
                if penalite == 0.0:
                    continue
                for res in documents[i]["chunks"]:
                    res["score_avant_departage_bypass_documents"] = res.get("score")
                    res["score"] = float(res.get("score", 0)) - penalite
                    type_recherche_avant = res.get("type_recherche") or ""
                    res["type_recherche"] = f"{type_recherche_avant}+departage_docs"

    def rechercher(self, question, top_k=None, filtres=None, mots_cles_expansion=None, verbeux=False):
        """
        Méthode principale du Service 5.
        Entrée :
        - question : question utilisateur ;
        - top_k : nombre maximum de résultats à retourner ;
        - filtres : filtres optionnels sur le payload Qdrant.
        - mots_cles_expansion : mots-clés d'expansion générés côté Service 6
          (avec synonymes du domaine, voir CorrecteurQuestion.corriger),
          utilisés UNIQUEMENT pour vectoriser la requête sparse/BM25 (voir
          étape 2 ci-dessous) — la recherche dense continue de se baser sur
          "question". None (par défaut) : le sparse retombe sur "question"
          elle-même, comportement inchangé. Raison : une phrase naturelle
          complète dilue le score BM25 sur des mots génériques ("quel",
          "comment"...) et noie le ou les mots réellement discriminants
          (constaté sur q08, voir questions_qui_ne_marchent_pas.json) — une
          requête réduite aux mots-clés importants redonne au sparse une
          vraie chance de matcher.
        - verbeux : si True, imprime le détail de chaque résultat sur
          stdout (debug manuel). False par défaut — avant ce paramètre,
          ce bloc s'exécutait systématiquement à chaque appel, y compris
          en production et dans les scripts d'éval qui lancent des
          centaines de questions en parallèle, où le volume de print()
          flush=True généré ralentissait fortement l'exécution.

        Étapes :
        1. Définir le nombre de résultats à retourner.
        2. Vectoriser la question utilisateur.
        3. Construire les filtres Qdrant.
        4. Lancer la recherche vectorielle.
        5. Convertir les résultats Qdrant.
        6. Lancer une recherche complémentaire par mots-clés.
        7. Combiner les deux recherches.
        8. Filtrer par score minimum.
        9. Retourner les meilleurs résultats.

        C'est cette méthode qui influence le plus :
        - la pertinence des sources ;
        - les réponses hors contexte ;
        - le nombre de sources envoyées au Service 6.
                
        """
        if top_k is None:
            top_k = self.nombre_max_resultats

        #On empêche de demander plus que la limite maximale configurée.
        top_k = min(top_k, self.nombre_max_resultats)

        vecteur_question = self.vectoriser_question(question)

        #construction du filtre eventuel
        filtre_qdrant = self.construire_filtre(filtres)

        # 1+2. Recherche vectorielle + mots-clés.
        index = {}

        if self.activer_recherche_hybride:
            # Variante expérimentale (branche test) : un seul pool fusionné
            # dense+sparse (Fusion.RRF côté Qdrant) remplace entièrement le
            # bloc vectorielle-puis-mots-clés-fait-à-la-main ci-dessous. Le
            # sparse BM25 porte une vraie pondération IDF (calculée par
            # Qdrant sur ce corpus, voir Modifier.IDF côté
            # scripts/migrer_hybride.py) : un mot rare comme un nom propre
            # pèse enfin plus qu'un mot juridique courant, contrairement au
            # scoring mots-clés existant (voir mémoire
            # service5-boilerplate-wrong-document-bug).
            #
            # requete_sparse : mots_cles_expansion s'il est fourni (question
            # réduite aux mots-clés + synonymes du domaine, voir la
            # docstring de rechercher() ci-dessus), sinon la question
            # elle-même — comportement inchangé quand aucune expansion
            # n'est disponible.
            requete_sparse = (mots_cles_expansion or "").strip() or question
            vecteur_sparse = self.vectoriser_question_sparse(requete_sparse)
            for r in self.recherche_hybride(
                vecteur_question, vecteur_sparse, filtre_qdrant, self.nombre_candidats
            ):
                res = self.convertir_resultat(r)
                cid = res.get("chunk_id")
                if cid and res.get("texte", "").strip():
                    res["type_recherche"] = "hybride_rrf"
                    index[cid] = res

            # Les références exactes (numéro d'arrêté/décret/titre foncier,
            # avec variantes zéro-paddées, voir construire_variantes_references)
            # restent un mécanisme séparé et complémentaire : ce n'est pas
            # un simple mot-clé rare, c'est une correspondance texte exacte
            # déjà fiable en soi, la fusion dense+sparse ne la remplace pas.
            correspondances_references = self.recherche_par_references(question, filtre_qdrant, 50)
            for item_reference in correspondances_references.values():
                res = self.convertir_resultat(item_reference["point"])
                if not (res.get("texte", "") or "").strip():
                    continue
                cid = res.get("chunk_id")
                if not cid:
                    continue

                score_reference = min(float(item_reference.get("idf_score", 0)), 0.95)
                if cid in index:
                    index[cid]["type_recherche"] = "hybride_rrf + reference_exacte"
                    index[cid]["score"] = max(index[cid].get("score", 0), score_reference)
                else:
                    res["type_recherche"] = "reference_exacte"
                    res["score"] = score_reference
                    index[cid] = res
                # Bypass posé après coup sur index[cid] dans les deux cas
                # ci-dessus : une référence exacte AUSSI trouvée par la
                # recherche hybride (cas fréquent, pas un cas limite) doit
                # rester protégée du reranker au même titre qu'une référence
                # trouvée seule.
                index[cid]["bypass_reranker"] = True

        else:
            # Chemin par défaut (inchangé) : recherche vectorielle, puis
            # recherche mots-clés faite à la main en boost additif.
            #On récupère d'abord plusieurs candidats depuis Qdrant.
            for r in self.recherche_vectorielle(vecteur_question, filtre_qdrant, self.nombre_candidats):
                res = self.convertir_resultat(r)
                cid = res.get("chunk_id")

                # on garde uniquement les resulats qui ont
                # un chunk id
                # un texte id
                if cid and res.get("texte", "").strip():
                    index[cid] = res

            """
            Elle complète la recherche vectorielle.

            Elle sert surtout à mieux retrouver :
            - les noms propres ;
            - les numéros de titres fonciers ;
            - les références exactes ;
            - les numéros de JO ;
            - les termes très précis.

            Attention :
            si les mots-clés sont trop génériques, cette étape peut aussi
            faire remonter des documents moins pertinents.

            """
            BOOST_MOTS_CLES = 0.25

            # Un résultat trouvé uniquement par mots-clés est accepté seulement
            # si la correspondance est très forte
            SEUIL_MOTS_CLES_SEULS = 0.4

            correspondances = self.recherche_par_mots_cles(question, filtre_qdrant, 50)

            # Recherche complémentaire par références exactes :
            # décret, arrêté, titre foncier, réquisition, marché, récépissé, etc.
            correspondances_references = self.recherche_par_references(question, filtre_qdrant, 50)

            # On fusionne les correspondances mots-clés et références.
            # Si un même point est trouvé deux fois, on garde le meilleur score.
            # On marque aussi les entrées issues de recherche_par_references :
            # contrairement à une co-occurrence générique de mots-clés (qui peut
            # matcher des documents sans rapport), une référence exacte
            # (décret/arrêté/loi/titre foncier/réquisition/...) retrouvée telle
            # quelle dans le titre ou le texte est un signal fort — elle ne doit
            # pas être bridée par le même plafond bas que les mots-clés seuls
            # (voir plus bas, et le score attribué dans recherche_par_references).
            for key, item_reference in correspondances_references.items():
                item_reference["est_reference"] = True
                if key not in correspondances:
                    correspondances[key] = item_reference
                else:
                    correspondances[key]["idf_score"] = max(
                        correspondances[key].get("idf_score", 0),
                        item_reference.get("idf_score", 0)
                    )
                    correspondances[key]["est_reference"] = True

            for item in correspondances.values():
                res = self.convertir_resultat(item["point"])
                if not (res.get("texte", "") or "").strip():
                    continue

                cid = res.get("chunk_id")
                #Le score keyword est transformé en boost.
                #Ce boost est ajouté au score vectoriel si le document à ete trouvé
                if not cid:
                    continue

                score_mots_cles = float(item.get("idf_score", 0))
                est_reference = bool(item.get("est_reference"))
                boost = score_mots_cles * BOOST_MOTS_CLES

                if est_reference:
                    # Référence exacte détectée pour ce chunk, qu'il soit
                    # aussi trouvé par la recherche vectorielle ou non — testé
                    # AVANT "cid in index" (contrairement à avant) : une
                    # référence exacte aussi trouvée par la recherche
                    # vectorielle prenait auparavant la branche boost additif
                    # ci-dessous, qui ignore totalement est_reference — ni le
                    # score élevé mérité (min(score_mots_cles, 0.95) plutôt
                    # qu'un simple boost additif), ni le bypass reranker
                    # (bypass_reranker plus bas) ne s'appliquaient alors, dans
                    # ce qui est le cas fréquent, pas un cas limite (bug
                    # trouvé et corrigé lors de l'audit backend du
                    # 2026-07-16, voir memoire correspondante). Une référence
                    # exacte mérite un score élevé, pas le plafond des
                    # mots-clés seuls ni un simple boost.
                    score_reference = min(score_mots_cles, 0.95)
                    if cid in index:
                        index[cid]["score_mots_cles"] = score_mots_cles
                        index[cid]["score"] = max(index[cid].get("score", 0), score_reference)
                    else:
                        res["score_vectoriel"] = 0
                        res["score_mots_cles"] = score_mots_cles
                        res["score"] = score_reference
                        index[cid] = res
                    index[cid]["type_recherche"] = "reference_exacte"
                    index[cid]["bypass_reranker"] = True

                elif cid in index:
                    # Document trouvé par les deux voies (mots-clés
                    # génériques, pas une référence) : boost additif, cas
                    # fiable mais moins fort qu'une référence exacte.
                    score_vectoriel = float(index[cid].get("score", 0))

                    index[cid]["score_vectoriel"] = score_vectoriel
                    index[cid]["score_mots_cles"] = score_mots_cles
                    index[cid]["type_recherche"] = "vectorielle + mots_cles"
                    # On ajoute un petit boost, mais on évite de gonfler trop le score.
                    index[cid]["score"] = min(score_vectoriel + boost, 1.0)

                else:
                    # Trouvé uniquement par keywords (absent du top vectoriel).
                    if score_mots_cles >= SEUIL_MOTS_CLES_SEULS:
                        res["score_vectoriel"] = 0
                        res["score_mots_cles"] = score_mots_cles
                        res["type_recherche"] = "mots_cles_seuls"

                        # Même traitement que les références exactes ci-dessus
                        # (et pour la même raison) : SEUIL_MOTS_CLES_SEULS filtre
                        # déjà pour ne garder que les correspondances mots-clés
                        # très fortes (ET quasi complet, voir
                        # recherche_par_mots_cles) — les plafonner quand même à
                        # 0.65 leur faisait perdre face à des résultats
                        # vectoriels sans rapport mais mieux notés (constaté :
                        # "quel est la formule du rpi ?" trouvait le bon extrait
                        # avec un score mots-clés parfait de 1.0, mais restait
                        # hors du top 5 à cause de ce plafond).
                        res["score"] = min(score_mots_cles, 0.95)
                        index[cid] = res

        # 3. Correspondance exacte sur numero_acte — priorité maximale.
        # Champ KEYWORD non tokenisé : pas de faux positifs, pas de tirets
        # coupés en deux, pas d'ex-aequo. Score fixé à 1.0 (au-dessus de
        # tout ce que les phases précédentes peuvent produire) pour que le
        # bon document ne se fasse jamais devancer par des correspondances
        # partielles sans rapport (voir extraire_candidats_numero_acte).
        # Complémentaire à recherche_par_references ci-dessus : celle-ci
        # travaille sur le texte tokenisé (variantes, score plafonné),
        # celle-là tape directement le champ structuré numero_acte.
        #
        # Utilise _scroll_filtre_complet (pagination complète, pas de
        # limite) : l'ancienne limite fixe de 10 coupait arbitrairement le
        # pool de candidats avant d'atteindre le bon chunk, parfois avant
        # même que le bon document n'y soit en entier (root-causé le
        # 2026-07-23 sur g0022/g0024, voir CLAUDE.md).
        types_acte_devines = self.extracteur.deviner_types_acte_par_numero(question)

        for candidat in self.extracteur.extraire_candidats_numero_acte(question):
            condition_numero = FieldCondition(key="numero_acte", match=MatchValue(value=candidat))

            points_candidat = []
            type_devine = types_acte_devines.get(candidat)
            if type_devine:
                # Désambiguïse les cas où deux actes de nature différente
                # partagent le même numero_acte brut (ex. LOI n° 2009-34 et
                # DECRET n° 2009-34, voir deviner_types_acte_par_numero) :
                # on filtre d'abord sur titre_document en plus du numéro, et
                # on ne retombe sur le filtre sans désambiguïsation que si
                # ça ne matche rien — jamais de perte de recall.
                condition_type = FieldCondition(
                    key="titre_document", match=MatchText(text=type_devine)
                )
                filtre_type = self._etendre_filtre(
                    filtre_qdrant, [condition_numero, condition_type]
                )
                points_candidat = self._scroll_filtre_complet(filtre_type)

            if not points_candidat:
                filtre_numero = self._etendre_filtre(filtre_qdrant, [condition_numero])
                points_candidat = self._scroll_filtre_complet(filtre_numero)

            for p in points_candidat:
                res = self.convertir_resultat(p)
                if not (res.get("texte", "") or "").strip():
                    continue
                cid = res.get("chunk_id")
                res["score"] = 1.0
                res["type_recherche"] = "numero_acte_exact"
                # Bypass explicite du reranking (voir appliquer_reranking) :
                # posé directement sur le candidat, jamais écrasable par une
                # autre voie de recherche qui trouverait aussi ce chunk.
                res["bypass_reranker"] = True
                index[cid] = res

        # 4. Reranking cross-encoder — garde-fous détaillés dans
        # appliquer_reranking (bypass reference_exacte/numero_acte_exact,
        # blend au lieu de remplacement, fallback si tout est rejeté).
        # Skip aussi pour les questions factuelles courtes (garde-fou 3),
        # où le cross-encoder juge mal des passages-réponses trop pauvres
        # sémantiquement (ex. "quel est le nom du président ?").
        if self.activer_reranking and not self.est_question_factuelle_courte(question):
            self.appliquer_reranking(question, index)

        # 5. Départage des candidats bypass_reranker=True, en deux niveaux :
        # d'abord l'ordre des chunks à l'intérieur de chaque document
        # (departager_bypass_par_document), puis l'ordre entre documents
        # restés ex-aequo au même plancher (departager_bypass_entre_documents).
        # Volontairement PAS conditionné par est_question_factuelle_courte :
        # ce garde-fou ne s'applique qu'au reranking principal (voir les
        # docstrings).
        if self.activer_reranking:
            self.departager_bypass_par_document(question, index)
            self.departager_bypass_entre_documents(question, index)

        """
        Dernière étape :
        - suppression des résultats sans texte ;
        - suppression des scores trop faibles ;
        - tri par score décroissant ;
        - limitation à top_k résultats.
        """

        resultats_filtres = self.filtrer_resultats_utiles(list(index.values()), top_k)
        meilleur_score = None

        if resultats_filtres:
            meilleur_score = resultats_filtres[0].get("score")

        if verbeux:
            print("\n===== DEBUG SERVICE 5 - RECHERCHE =====", flush=True)
            print(f"Question              : {question}", flush=True)
            print(f"Filtres               : {filtres}", flush=True)
            print(f"Candidats indexés     : {len(index)}", flush=True)
            print(f"Résultats fiables     : {len(resultats_filtres)}", flush=True)
            print(f"Score minimum         : {self.score_minimum}", flush=True)
            print(f"Meilleur score        : {meilleur_score}", flush=True)

            for i, resultat in enumerate(resultats_filtres, start=1):
                print("\n----------------------------------------", flush=True)
                print(f"Résultat {i}", flush=True)
                print(f"  score           : {resultat.get('score')}", flush=True)
                print(f"  type_recherche  : {resultat.get('type_recherche', 'vectorielle')}", flush=True)
                print(f"  document_id     : {resultat.get('document_id')}", flush=True)
                print(f"  chunk_id        : {resultat.get('chunk_id')}", flush=True)
                print(f"  titre           : {resultat.get('titre_document')}", flush=True)
                print(f"  jo              : {resultat.get('numero_jo')}", flush=True)
                print(f"  texte           : {resultat.get('texte')[:100]}...", flush=True)

            print("=========================================\n", flush=True)
        return resultats_filtres

    def afficher_resultats(self, resultats):
        """
        Affiche les résultats de manière lisible dans le terminal.
        
        Cette méthode sert surtout pour les tests ou le debug local.
        Elle n'est pas utilisée directement par l'API FastAPI.

        Elle permet de vérifier rapidement :
        - les scores ;
        - les documents retrouvés ;
        - les pages ;
        - le texte du segment.
        """

        if resultats is None or len(resultats) == 0:
            print("Aucun résultat pertinent trouvé.")
            return

        print()
        print("===== Résultats de recherche =====")

        for index, resultat in enumerate(resultats, start=1):
            print()
            print("----------------------------------")
            print("Résultat", index, "\n")
            print("Score :", round(resultat["score"], 4))
            print("Document :", resultat["titre_document"])
            print("Type :", resultat["type_document"])
            print("Page :", resultat["page_debut"], "à", resultat["page_fin"])
            print("Section :", resultat["titre_section"])

            texte = resultat["texte"]

            if texte is None or texte.strip() == "":
                print("Texte : aucun texte trouvé dans le payload Qdrant")
            else:
                # On limite l'affichage pour ne pas remplir tout le terminal.
                texte_court = texte[:700]

                if len(texte) > 700:
                    texte_court += "..."

                print("Texte :", texte_court)

        print()
        print("==================================")

    def fermer(self):
        """
        Ferme proprement la connexion Qdrant.
        """

        self.client.close()