"""
Logique métier du Service 2 - Segmentation.

Ce fichier contient les règles de découpage des documents du Journal Officiel.
Il ne fait ni extraction PDF, ni OCR : le texte est déjà récupéré par le
Service 1 ou par le pipeline d'ingestion depuis PostgreSQL.

Le rôle de ce service est de transformer un document complet en plusieurs
segments courts, cohérents et exploitables par le Service 3 de vectorisation.
"""

import re
import unicodedata

try:
    from .construction_segment import ConstructeurSegment
except ImportError:
    from construction_segment import ConstructeurSegment


class SegmentationDocument:
    """
    Service 2 : Segmentation des documents du Journal Officiel.

    Fonctionnement :
    - les documents viennent de PostgreSQL via ingestion_sql.py ;
    - le texte est déjà extrait ;
    - on ne fait donc plus d'extraction PDF ni d'OCR ici.

    Stratégie :
    - annonce courte : 1 annonce = 1 chunk ;
    - annonce longue : découpage par blocs avec overlap ;
    - texte normatif : découpage prioritaire par ARTICLE ;
    - sinon : découpage par titres juridiques ;
    - sinon : découpage par blocs de mots avec overlap.

    Le chevauchement entre les blocs permet de limiter la perte de contexte
    entre deux segments consécutifs.

    La construction du SegmentDocument lui-même (nettoyage du texte,
    métadonnées Journal Officiel) est déléguée à ConstructeurSegment : cette
    classe-ci ne s'occupe que de décider où couper le texte.
    """

    # Seuil (en moyenne de mots par "phrase" détectée) au-delà duquel un
    # texte est considéré comme n'ayant pas de vraie ponctuation de phrase
    # exploitable (ex. une liste de données brutes comme une carte
    # électorale, où les quelques points rencontrés viennent d'abréviations
    # comme "C.T.P." et non de vraies fins de phrase). Mesuré sur le corpus
    # réel le 2026-07-22 : une convention minière normale a une moyenne
    # ~30 mots/phrase (phrase la plus longue : 358 mots) ; une carte
    # électorale une moyenne ~266 mots/phrase (jusqu'à 8067 mots pour une
    # seule "phrase"). 150 sépare clairement les deux cas mesurés.
    SEUIL_MOYENNE_MOTS_PAR_PHRASE = 150

    # Nombre minimum de points "N.1", "N.2"... détectés à l'intérieur d'un
    # même article pour déclencher un découpage par point plutôt que de
    # garder l'article comme un seul chunk (ou de le découper par blocs de
    # mots/phrases s'il dépasse taille_max_mots). En dessous de ce seuil,
    # une seule occurrence de "N.M" est plus probablement une référence
    # isolée qu'une vraie énumération. Mesuré le 2026-07-29 sur les 22
    # conventions minières du corpus (public.text_normatifs) : toutes en
    # ont au moins 2, souvent des dizaines — voir CLAUDE.md pour le détail
    # et pour la mesure de dilution sémantique que ce découpage corrige
    # (ex. Article 3 d'une convention minière regroupant 15 définitions
    # différentes sous un seul chunk).
    NOMBRE_MIN_POINTS_ARTICLE = 2

    def __init__(self, taille_max_mots=500, overlap_mots=80):
        #Initialise les paramètres de segmentation.
        self.taille_max_mots = taille_max_mots
        self.overlap_mots = overlap_mots
        self.constructeur = ConstructeurSegment()

    def segmenter_document(self, document):
        """
        Découpe un Document en liste de SegmentDocument.

        Compatible avec les documents construits par ingestion_sql.py :
            document.pages = [{"page": 1, "texte": texte}]

        etapes :
        1. recupere le texte depuisles pages du doc
        2. nettoiyer et normaliser le texte
        3. identifier le type de document
        4. appliquer la stategie de segmentation adaptée

        """

        texte = self.constructeur.recuperer_texte_document(document)
        texte = self.constructeur.nettoyer_texte(texte)

        if not texte:
            return []

        type_document = self._normaliser_type(
            self.constructeur.get_attr(document, "type_document", "")
        )

        type_acte = self._normaliser_type(
            self.constructeur.get_attr(document, "type_acte", "")
        )

        if type_document == "annonce":
            return self._segmenter_annonce(document, texte)

        if type_document in {"texte normatif", "texte_normatif"}:
            return self._segmenter_texte_normatif(document, texte, type_acte)

        return self._segmenter_par_blocs(
            document=document,
            texte=texte,
            titre_section_base="Document",
            page_debut=1,
            page_fin=1,
        )

    def _segmenter_annonce(self, document, texte):
        """
        Une annonce est généralement une autonome
        elle correspond à une seule infomartion

        si l'annonce est courte, elle devient un seul segment

        Si elle est longue, on la coupe en plusieurs blocs avec chevauchement
        """

        if self.constructeur.compter_mots(texte) <= self.taille_max_mots:
            return [
                self.constructeur.construire_segment(
                    document=document,
                    texte=texte,
                    titre_section="Annonce complète",
                    ordre=1,
                    page_debut=1,
                    page_fin=1,
                )
            ]

        return self._segmenter_par_blocs(
            document=document,
            texte=texte,
            titre_section_base="Annonce",
            page_debut=1,
            page_fin=1,
        )

    def _segmenter_texte_normatif(self, document, texte, type_acte):
        """
        Découpe un texte normatif

        La méthode applique une stratégie progressive :
        1. découpage par articles si des articles sont détectés ;
        2. découpage par titres juridiques si aucun article n'est trouvé ;
        3. découpage simple par blocs de mots en dernier recours.

        Cette priorité permet de conserver au maximum la structure juridique
        du texte original.

        """

        segments_articles = self._segmenter_par_articles(document, texte)
        if segments_articles:
            return segments_articles

        segments_titres = self._segmenter_par_titres_juridiques(document, texte)
        if segments_titres:
            return segments_titres

        titre_base = type_acte or "Texte normatif"

        return self._segmenter_par_blocs(
            document=document,
            texte=texte,
            titre_section_base=titre_base,
            page_debut=1,
            page_fin=1,
        )

    def _segmenter_par_articles(self, document, texte):
        """
        Détecte notamment : ARTICLE PREMIER, Article 1er, ARTICLE 1, Art. 2.

        Chaque article devient un segment lorsque sa taille est acceptable.
        Si un article est trop long, il est lui-même découpé en sous-blocs.
        """

        pattern_article = re.compile(
            r"(?im)"
            r"(?=^"
            r"\s*"
            # \.? optionnel après le mot-clé : certains documents écrivent
            # "Article. 3.-" (point juste après "Article") au lieu de
            # "Article 3.-" — sans cette tolérance, ce genre de marqueur
            # n'est jamais détecté comme frontière d'article (voir
            # CLAUDE.md, bug root-causé le 2026-07-22 sur texte_normatif_5041).
            r"(?:ARTICLE|Article|Art|ART)\.?"
            r"\s+"
            r"(?:"
            r"premier|Premier|PREMIER|"
            r"1er|1ER|"
            # "unique" (lois \u00e0 article unique) : v\u00e9rifi\u00e9 sur le corpus r\u00e9el
            # (public.text_normatifs), 124 documents concern\u00e9s. bis/ter et
            # la num\u00e9rotation \u00e0 tiret ("12-1"), test\u00e9es en m\u00eame temps,
            # n'avaient en revanche AUCUNE occurrence r\u00e9elle en t\u00eate de
            # ligne dans ce corpus (les seules trouv\u00e9es \u00e9taient des
            # citations d'articles d'autres textes en plein milieu d'une
            # phrase, jamais match\u00e9es par ce regex de toute fa\u00e7on) \u2014 pas
            # ajout\u00e9es, complexit\u00e9 inutile pour ce corpus.
            r"unique|"
            r"\d+(?:er)?|"
            r"[IVXLCDM]+"
            r")"
            r"(?:\s*[-:.\u2013\u2014])?"
            r")"
        )

        positions = [match.start() for match in pattern_article.finditer(texte)]

        if not positions:
            return []

        morceaux = []

        for index, debut in enumerate(positions):
            fin = positions[index + 1] if index + 1 < len(positions) else len(texte)
            morceau = texte[debut:fin].strip()

            if morceau:
                morceaux.append(morceau)

        segments = []
        ordre = 1

        for morceau in morceaux:
            titre_article = self._extraire_titre_article(morceau)

            segments_points = self._diviser_article_par_points(
                document, morceau, titre_article, ordre
            )
            if segments_points:
                segments.extend(segments_points)
                ordre += len(segments_points)
                continue

            if self.constructeur.compter_mots(morceau) > self.taille_max_mots:
                sous_segments = self._segmenter_par_blocs(
                    document=document,
                    texte=morceau,
                    titre_section_base=titre_article,
                    page_debut=1,
                    page_fin=1,
                    ordre_depart=ordre,
                )

                segments.extend(sous_segments)
                ordre += len(sous_segments)

            else:
                segment = self.constructeur.construire_segment(
                    document=document,
                    texte=morceau,
                    titre_section=titre_article,
                    ordre=ordre,
                    page_debut=1,
                    page_fin=1,
                )

                segments.append(segment)
                ordre += 1

        return segments

    def _extraire_numero_article(self, titre_article):
        """
        Extrait le numéro purement numérique d'un titre d'article ("Article
        22", "Art. 22" -> "22"). None si l'article n'est pas numéroté avec
        des chiffres (ex. "Article premier", "Article unique", "Article
        IV") : le découpage par points N.1/N.2 ne peut pas s'appliquer dans
        ce cas (rien à quoi rattacher les points), l'appelant retombe sur
        le comportement existant.
        """
        match = re.search(r"\d+", titre_article)
        return match.group(0) if match else None

    def _diviser_article_par_points(self, document, morceau, titre_article, ordre_depart):
        """
        Découpe un article en sous-segments sur ses points numérotés
        ("Article 22.- ... 22.1 ... 22.2 ...") plutôt que de le garder
        comme un seul chunk.

        Pourquoi : beaucoup d'articles de conventions minières (et
        possiblement d'autres textes utilisant la même convention de
        rédaction) regroupent plusieurs clauses ou définitions distinctes
        sous un seul article, chacune introduite par "N.1", "N.2"... Sans
        ce découpage, un chunk peut mélanger jusqu'à 15 définitions
        différentes (ex. Article 3 d'une convention minière), diluant le
        signal sémantique de chacune — mesuré le 2026-07-29 : la
        similarité embedding d'une définition précise ("Gisement : ...")
        chute d'environ 0.42 à 0.28 une fois noyée dans les 14 autres
        définitions du même chunk (voir CLAUDE.md).

        Le texte avant le premier point (l'en-tête de l'article, ex.
        "Article 22.- Financement des activités...") est rattaché au
        premier point plutôt que de former un chunk orphelin trop court.
        Le titre de chaque sous-segment garde le numéro d'article ET le
        numéro de point (ex. "Article 22 - 22.1") pour ne pas perdre le
        contexte de citation.

        Renvoie None si l'article n'a pas de numéro exploitable ou si
        moins de NOMBRE_MIN_POINTS_ARTICLE points sont détectés — dans ce
        cas l'appelant retombe sur le comportement existant (découpage par
        blocs si trop long, sinon un seul segment).
        """
        numero = self._extraire_numero_article(titre_article)
        if not numero:
            return None

        # "(?<!\d)" + numéro exact évite qu'un autre article (ex. 2.1) ne
        # soit confondu avec celui-ci. Le "." optionnel après les chiffres
        # tolère les deux formats vus dans le corpus ("22.1 La société" et
        # "3.12. Exploitation :"). Le lookahead sur une majuscule (accents
        # compris) évite de confondre un point avec un montant écrit avec
        # un point comme séparateur (ex. "22.500" francs), qui n'est jamais
        # suivi directement d'une majuscule.
        pattern_point = re.compile(
            rf"(?<!\d){re.escape(numero)}\.(\d{{1,3}})\.?\s+(?=[A-ZÀ-ÞŒ])"
        )
        correspondances = list(pattern_point.finditer(morceau))

        if len(correspondances) < self.NOMBRE_MIN_POINTS_ARTICLE:
            return None

        segments = []
        ordre = ordre_depart

        for index, match in enumerate(correspondances):
            debut = match.start() if index > 0 else 0
            fin = (
                correspondances[index + 1].start()
                if index + 1 < len(correspondances)
                else len(morceau)
            )
            morceau_point = morceau[debut:fin].strip()
            if not morceau_point:
                continue

            titre_point = f"{titre_article} - {numero}.{match.group(1)}"

            if self.constructeur.compter_mots(morceau_point) > self.taille_max_mots:
                sous_segments = self._segmenter_par_blocs(
                    document=document,
                    texte=morceau_point,
                    titre_section_base=titre_point,
                    page_debut=1,
                    page_fin=1,
                    ordre_depart=ordre,
                )
                segments.extend(sous_segments)
                ordre += len(sous_segments)
            else:
                segment = self.constructeur.construire_segment(
                    document=document,
                    texte=morceau_point,
                    titre_section=titre_point,
                    ordre=ordre,
                    page_debut=1,
                    page_fin=1,
                )
                segments.append(segment)
                ordre += 1

        return segments

    def _segmenter_par_titres_juridiques(self, document, texte):
        """
        Découpe un document à partir des titres juridiques détectés.

        Cette méthode est utilisée en fallback lorsque le découpage par articles
        n'a pas donné de résultat.

        Chaque partie détectée devient un segment si sa taille est acceptable.
        Si une partie est trop longue, elle est découpée en sous-blocs.

        """

        pattern_titre = re.compile(
            r"(?im)"
            r"(?=^"
            r"\s*"
            r"(?:TITRE|Titre|CHAPITRE|Chapitre|SECTION|Section|SOUS-SECTION|Sous-section)"
            r"\s+"
            r".+"
            r")"
        )

        positions = [match.start() for match in pattern_titre.finditer(texte)]

        if not positions:
            return []

        morceaux = []

        for index, debut in enumerate(positions):
            fin = positions[index + 1] if index + 1 < len(positions) else len(texte)
            morceau = texte[debut:fin].strip()

            if morceau:
                morceaux.append(morceau)

        segments = []
        ordre = 1

        for morceau in morceaux:
            titre_section = self._extraire_premiere_ligne(morceau)

            if self.constructeur.compter_mots(morceau) > self.taille_max_mots:
                sous_segments = self._segmenter_par_blocs(
                    document=document,
                    texte=morceau,
                    titre_section_base=titre_section,
                    page_debut=1,
                    page_fin=1,
                    ordre_depart=ordre,
                )

                segments.extend(sous_segments)
                ordre += len(sous_segments)

            else:
                segment = self.constructeur.construire_segment(
                    document=document,
                    texte=morceau,
                    titre_section=titre_section,
                    ordre=ordre,
                    page_debut=1,
                    page_fin=1,
                )

                segments.append(segment)
                ordre += 1

        return segments


    def _segmenter_par_blocs(
        self,
        document,
        texte,
        titre_section_base,
        page_debut=1,
        page_fin=1,
        ordre_depart=1,
    ):
        """
        Découpe un texte long en blocs avec chevauchement.

        Cette méthode est utilisée lorsque :
        - une annonce est trop longue ;
        - un article est trop long ;
        - aucun article ou titre juridique n'a été détecté.

        Le chevauchement permet de répéter une partie du contexte entre deux
        segments successifs. Cela aide le Service 3 et le moteur de recherche
        vectorielle à conserver une continuité sémantique.

        Le découpage essaie de respecter les frontières de phrase (un chunk,
        et son chevauchement avec le suivant, commencent et finissent sur une
        vraie fin de phrase plutôt qu'au milieu). Certains documents n'ont
        toutefois aucune ponctuation de phrase exploitable (ex. une liste de
        données brutes comme une carte électorale) : dans ce cas il n'y a pas
        de frontière naturelle à respecter, et on retombe sur un découpage
        par compte de mots simple (comportement historique de cette méthode).
        """

        mots = texte.split()

        if not mots:
            return []

        if len(mots) <= self.taille_max_mots:
            return [
                self.constructeur.construire_segment(
                    document=document,
                    texte=" ".join(mots),
                    titre_section=titre_section_base,
                    ordre=ordre_depart,
                    page_debut=page_debut,
                    page_fin=page_fin,
                )
            ]

        phrases = self._decouper_en_phrases(texte)

        moyenne_mots_par_phrase = (
            len(mots) / len(phrases) if phrases else float("inf")
        )

        if not phrases or moyenne_mots_par_phrase > self.SEUIL_MOYENNE_MOTS_PAR_PHRASE:
            # Pas de ponctuation de phrase exploitable (aucun point trouvé,
            # ou seulement quelques points isolés noyés dans un texte sans
            # structure de phrase réelle) : aucune frontière naturelle
            # fiable, on retombe sur le découpage par mots historique.
            return self._segmenter_par_blocs_mots(
                mots=mots,
                document=document,
                titre_section_base=titre_section_base,
                page_debut=page_debut,
                page_fin=page_fin,
                ordre_depart=ordre_depart,
            )

        return self._segmenter_par_blocs_phrases(
            phrases=phrases,
            document=document,
            titre_section_base=titre_section_base,
            page_debut=page_debut,
            page_fin=page_fin,
            ordre_depart=ordre_depart,
        )

    def _decouper_en_phrases(self, texte):
        """
        Découpe un texte en phrases approximatives, sur la ponctuation de fin
        de phrase (. ! ?) suivie d'un espace.

        Approximatif à dessein : certaines abréviations juridiques (ex.
        "Art.", "M.") produiront une coupure supplémentaire qui n'est pas
        une vraie fin de phrase. Ce n'est pas grave ici — ça ne fait
        qu'ajouter une frontière de plus parmi lesquelles _segmenter_par_blocs_phrases
        choisit, jamais une coupure au milieu d'un mot. Un texte sans aucune
        ponctuation de ce type (ex. une liste de données) donne une seule
        "phrase" contenant tout le texte : c'est ce signal que
        _segmenter_par_blocs utilise pour retomber sur le découpage par mots.
        """
        if not texte:
            return []

        phrases = re.split(r"(?<=[.!?])\s+", texte.strip())
        return [phrase for phrase in phrases if phrase]

    def _segmenter_par_blocs_mots(
        self,
        mots,
        document,
        titre_section_base,
        page_debut=1,
        page_fin=1,
        ordre_depart=1,
    ):
        """
        Découpe une liste de mots en blocs de taille fixe avec chevauchement.

        Fallback utilisé quand le texte n'a aucune ponctuation de phrase
        exploitable (voir _segmenter_par_blocs) : sans frontière naturelle,
        un compte de mots est la seule option.
        """

        segments = []

        pas = self.taille_max_mots - self.overlap_mots
        if pas <= 0:
            pas = self.taille_max_mots

        debut = 0
        ordre = ordre_depart
        numero_partie = 1

        while debut < len(mots):
            fin = debut + self.taille_max_mots
            bloc_mots = mots[debut:fin]
            texte_bloc = " ".join(bloc_mots).strip()

            if texte_bloc:
                segment = self.constructeur.construire_segment(
                    document=document,
                    texte=texte_bloc,
                    titre_section=f"{titre_section_base} - partie {numero_partie}",
                    ordre=ordre,
                    page_debut=page_debut,
                    page_fin=page_fin,
                )

                segments.append(segment)

            if fin >= len(mots):
                break

            debut += pas
            ordre += 1
            numero_partie += 1

        return segments

    def _segmenter_par_blocs_phrases(
        self,
        phrases,
        document,
        titre_section_base,
        page_debut=1,
        page_fin=1,
        ordre_depart=1,
    ):
        """
        Découpe une liste de phrases en blocs avec chevauchement, en
        n'incluant que des phrases entières dans chaque bloc et dans son
        chevauchement avec le bloc suivant.

        Si une phrase à elle seule dépasse déjà taille_max_mots (rare : un
        très long paragraphe sans ponctuation interne), elle est repliée sur
        _segmenter_par_blocs_mots pour cette phrase uniquement — dans ce cas
        précis il n'y a pas de frontière de phrase plus fine à respecter.
        """

        segments = []
        ordre = ordre_depart
        numero_partie = 1
        n = len(phrases)
        index_debut = 0

        while index_debut < n:
            mots_courant = 0
            index_fin = index_debut

            while index_fin < n:
                mots_phrase = self.constructeur.compter_mots(phrases[index_fin])
                if mots_courant > 0 and mots_courant + mots_phrase > self.taille_max_mots:
                    break
                mots_courant += mots_phrase
                index_fin += 1

            if index_fin == index_debut:
                # Une seule phrase dépasse déjà taille_max_mots à elle seule :
                # pas de frontière de phrase plus fine disponible, fallback
                # mot à mot pour cette phrase précise.
                sous_segments = self._segmenter_par_blocs_mots(
                    mots=phrases[index_debut].split(),
                    document=document,
                    titre_section_base=titre_section_base,
                    page_debut=page_debut,
                    page_fin=page_fin,
                    ordre_depart=ordre,
                )
                segments.extend(sous_segments)
                ordre += len(sous_segments)
                numero_partie += len(sous_segments)
                index_debut += 1
                continue

            bloc_phrases = phrases[index_debut:index_fin]
            texte_bloc = " ".join(bloc_phrases).strip()

            if texte_bloc:
                segment = self.constructeur.construire_segment(
                    document=document,
                    texte=texte_bloc,
                    titre_section=f"{titre_section_base} - partie {numero_partie}",
                    ordre=ordre,
                    page_debut=page_debut,
                    page_fin=page_fin,
                )
                segments.append(segment)

            if index_fin >= n:
                break

            # Chevauchement : reculer d'un nombre entier de phrases pour
            # totaliser environ overlap_mots avant de reprendre le bloc
            # suivant — jamais une phrase coupée en deux.
            mots_overlap = 0
            index_overlap = index_fin

            while index_overlap > index_debut:
                mots_phrase = self.constructeur.compter_mots(phrases[index_overlap - 1])
                if mots_overlap > 0 and mots_overlap + mots_phrase > self.overlap_mots:
                    break
                mots_overlap += mots_phrase
                index_overlap -= 1

            nouveau_debut = index_overlap
            if nouveau_debut <= index_debut:
                nouveau_debut = index_fin

            index_debut = nouveau_debut
            ordre += 1
            numero_partie += 1

        return segments

    def _extraire_titre_article(self, texte):
        """
        Extrait le titre d'un article à partir de sa première ligne.

        Si un intitulé d'article est reconnu, il est utilisé comme titre
        de section du segment. Sinon, la première ligne du texte est utilisée.

        """
        premiere_ligne = self._extraire_premiere_ligne(texte)

        match = re.match(
            r"(?i)^\s*((?:ARTICLE|Art)\.?\s+(?:premier|1er|\d+(?:er)?|[IVXLCDM]+))",
            premiere_ligne,
        )

        if match:
            return match.group(1).strip()

        return premiere_ligne[:120]

    def _extraire_premiere_ligne(self, texte):
        """
        Retourne la première ligne non vide d'un texte.

        Cette méthode sert à produire un titre de section lisible lorsque
        le document ne contient pas de titre structuré clairement détectable.

        """
        if not texte:
            return "Section"

        for ligne in texte.split("\n"):
            ligne = ligne.strip()
            if ligne:
                return ligne[:150]

        return "Section"

    def _normaliser_type(self, valeur):
        """
        Normalise un type de document ou un type d'acte.

        La normalisation permet de comparer plus facilement les types,
        même si les données contiennent des majuscules, des accents,
        des underscores ou des espaces irréguliers.

        """
        if valeur is None:
            return ""

        valeur = str(valeur).strip().lower().replace("_", " ")
        valeur = unicodedata.normalize("NFD", valeur)
        valeur = "".join(
            caractere for caractere in valeur
            if unicodedata.category(caractere) != "Mn"
        )
        valeur = re.sub(r"\s+", " ", valeur)

        return valeur
