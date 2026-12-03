import re
import unicodedata


class ExtracteurReferences:
    """
    Extraction de références juridiques/administratives depuis une question
    utilisateur (décrets, arrêtés, lois, titres fonciers, etc.).

    Cette classe ne dépend ni de Qdrant ni du modèle d'embedding : c'est du
    texte pur (regex/normalisation), séparé de RechercheDocument pour ne pas
    mélanger cette logique avec l'orchestration de la recherche.
    """

    def normaliser_texte_question(self, question, supprimer_accents=True):
        """
        Normalise la question utilisateur pour faciliter la détection
        des références juridiques ou administratives.

        Cette méthode permet de reconnaître les mêmes références même si
        l'utilisateur écrit :
        - décret / decret ;
        - arrêté / arrete ;
        - numéro / numero / n° ;
        - TF / titre foncier.

        Exemple :
        "Arrêté n° 000707" devient plus facile à comparer avec
        "arrete n° 000707".

        supprimer_accents=False : à utiliser pour construire les mots-clés
        envoyés à Qdrant (voir extraire_mots_cles). L'index Qdrant sur
        titre_document/texte fait un match texte EXACT sur les tokens, sans
        repli accent-insensible côté serveur ("arrete" ne matche jamais
        "arrêté", vérifié directement sur l'index) : désaccentuer avant
        d'interroger Qdrant garantissait donc que tout mot-clé accentué
        ("arrêté", "décret", "société", "création"...), soit l'essentiel du
        vocabulaire juridique français, ne matchait jamais rien. La
        détection de références (regex sur des mots-clés ASCII comme
        "decret"/"arrete") continue elle d'appeler cette méthode avec la
        valeur par défaut (True), car ces regex sont écrites sans accent
        pour reconnaître indifféremment "décret" et "decret".
        """

        if question is None:
            return ""

        texte = question.lower()

        # On uniformise les différentes façons d'écrire "numéro".
        texte = texte.replace("numéro", "n°")
        texte = texte.replace("numero", "n°")
        texte = texte.replace("nº", "n°")
        texte = texte.replace("no ", "n° ")
        texte = texte.replace("n°", "n° ")

        # On normalise les apostrophes.
        for apos in ("'", "’", "`", "´"):
            texte = texte.replace(apos, " ")

        if supprimer_accents:
            # On supprime les accents pour reconnaître aussi :
            # "arrete" au lieu de "arrêté", "decret" au lieu de "décret", etc.
            texte = unicodedata.normalize("NFD", texte)
            texte = "".join(
                caractere
                for caractere in texte
                if unicodedata.category(caractere) != "Mn"
            )

        # On réduit les espaces multiples.
        texte = re.sub(r"\s+", " ", texte).strip()

        return texte

    def extraire_references_question(self, question):
        """
        Extrait les références importantes présentes dans une question utilisateur.

        Cette méthode sert à repérer les questions du type :
        - "Que dit le décret n° 2026-94 ?"
        - "Donne-moi l'arrêté 000707"
        - "Qui possède le titre foncier n° 7.692/NGA ?"
        - "Avis de perte du TF 6504/DK"
        - "Réquisition n° 533"
        - "Marché n° S-3147/23"

        Résultat :
        {
            "decrets": [...],
            "arretes": [...],
            "lois": [...],
            "titres_fonciers": [...],
            "requisitions": [...],
            "marches": [...],
            "recepisses": [...],
            "journal_officiel": [...],
            "avis_perte": True/False,
            "demande_immatriculation": True/False
        }

        Important :
        Cette extraction ne remplace pas la recherche vectorielle.
        Elle ajoute seulement des indices précis pour mieux retrouver
        les actes qui ont un numéro.
        """

        q = self.normaliser_texte_question(question)

        references = {
            "decrets": [],
            "arretes": [],
            "lois": [],
            "titres_fonciers": [],
            "requisitions": [],
            "marches": [],
            "recepisses": [],
            "journal_officiel": [],
            "avis_perte": False,
            "demande_immatriculation": False,
        }

        # Décret n° 2026-94 / decret 2026-94
        references["decrets"] = re.findall(
            r"\bdecret\s*(?:n\s*[°o]?\s*)?(\d{4}\s*[-/]\s*\d+)\b",
            q
        )

        # Arrêté ministériel n° 000707 / arrêté conjoint n° 043676 / arrete 707
        references["arretes"] = re.findall(
            r"\barrete(?:\s+ministeriel|\s+conjoint|\s+interministeriel)?\s*(?:n\s*[°o]?\s*)?(\d{1,6})\b",
            q
        )

        # Loi n° 2016-32
        references["lois"] = re.findall(
            r"\bloi\s*(?:n\s*[°o]?\s*)?(\d{4}\s*[-/]\s*\d+)\b",
            q
        )

        # Titre foncier n° 7.692/NGA, TF 6504/DK, TF n° 12.037/R
        references["titres_fonciers"] = re.findall(
            r"\b(?:titre\s+foncier|tf)\s*(?:n\s*[°o]?\s*)?([0-9][0-9\s.]*\s*/\s*[a-z]{1,5})\b",
            q
        )

        # Réquisition n° 533
        references["requisitions"] = re.findall(
            r"\brequisition\s*(?:n\s*[°o]?\s*)?(\d+)\b",
            q
        )

        # Marché n° S-3147/23, Marché n° T0165/22, avenant n° T2876/24
        references["marches"] = re.findall(
            r"\b(?:marche|avenant)\s*(?:n\s*[°o]?\s*)?([a-z]?\s*-?\s*\d+\s*[/.-]\s*\d+)\b",
            q
        )

        # Récépissé de déclaration de création de l'Association n° 022748/MISP/DGAT/DLPL/DAPA
        references["recepisses"] = re.findall(
            r"\b(?:recepisse|association)\s*(?:de\s+declaration)?\s*(?:de\s+creation)?\s*(?:n\s*[°o]?\s*)?([\d/]+[a-z/]*)\b",
            q
        )

        # Journal officiel n° 7893 / JO n° 7893
        references["journal_officiel"] = re.findall(
            r"\b(?:journal\s+officiel|jo)\s*(?:n\s*[°o]?\s*)?(\d{3,5})\b",
            q
        )

        # Avis de perte
        if "avis de perte" in q or "perte du titre foncier" in q or "perte du tf" in q:
            references["avis_perte"] = True

        # Avis de demande d'immatriculation
        # Uniquement sur la phrase complète : "immatriculation" seul est un
        # mot bien trop courant dans le corpus foncier (arrêtés, décrets,
        # récépissés...) pour servir de référence exacte — voir
        # construire_variantes_references, où il était ajouté tel quel comme
        # variante de recherche texte, faisant matcher n'importe quel
        # document contenant ce mot avec un score de référence exacte
        # (0.95, reranker bypassé), noyant le vrai document (constaté sur
        # l'éval grand_echantillon_qui_ne_marchent_pas, ex. g0108/g0116/g0121).
        if "demande d immatriculation" in q:
            references["demande_immatriculation"] = True

        # On nettoie les espaces inutiles dans les références trouvées.
        for cle, valeurs in references.items():
            if isinstance(valeurs, list):
                references[cle] = [
                    re.sub(r"\s+", "", valeur).strip()
                    for valeur in valeurs
                    if valeur is not None and valeur.strip() != ""
                ]

        return references

    def construire_variantes_references(self, references):
        """
        Construit plusieurs variantes de recherche à partir des références détectées.

        Exemple :
        Si l'utilisateur écrit "arrêté 707", on ajoute aussi "000707",
        car dans le Journal officiel le numéro peut être écrit avec des zéros.

        Exemple :
        Si l'utilisateur écrit "TF 7692/NGA", on cherche aussi les formes proches
        comme "titre foncier n° 7692/NGA".

        Cette méthode aide la recherche par mots-clés à retrouver les documents
        qui contiennent des numéros précis.
        """

        variantes = []

        def ajouter(valeur):
            """
            Ajoute une variante seulement si elle n'est pas vide
            et si elle n'existe pas déjà.
            """
            if valeur is None:
                return

            valeur = str(valeur).strip().lower()

            if valeur == "":
                return

            if valeur not in variantes:
                variantes.append(valeur)

        for numero in references.get("decrets", []):
            numero = numero.replace(" ", "")
            ajouter(numero)
            ajouter(f"decret {numero}")
            ajouter(f"decret n° {numero}")

        for numero in references.get("arretes", []):
            numero = numero.replace(" ", "")

            # On évite de chercher un petit numéro seul comme "707",
            # car il pourrait apparaître ailleurs sans être un arrêté.
            if len(numero) >= 4:
                ajouter(numero)

            ajouter(f"arrete {numero}")
            ajouter(f"arrete n° {numero}")

            # Certains arrêtés sont écrits avec des zéros devant : 000707.
            # Si l'utilisateur tape "707", on cherche aussi "000707".
            if numero.isdigit() and len(numero) < 6:
                numero_avec_zeros = numero.zfill(6)
                ajouter(numero_avec_zeros)
                ajouter(f"arrete {numero_avec_zeros}")
                ajouter(f"arrete n° {numero_avec_zeros}")

        for numero in references.get("lois", []):
            numero = numero.replace(" ", "")
            ajouter(numero)
            ajouter(f"loi {numero}")
            ajouter(f"loi n° {numero}")

        for numero in references.get("titres_fonciers", []):
            numero = numero.replace(" ", "")
            ajouter(numero)
            ajouter(numero.replace(".", ""))
            ajouter(f"tf {numero}")
            ajouter(f"tf n° {numero}")
            ajouter(f"titre foncier {numero}")
            ajouter(f"titre foncier n° {numero}")

        for numero in references.get("requisitions", []):
            numero = numero.replace(" ", "")

            # Même logique que pour les arrêtés :
            # on évite de chercher un petit numéro seul.
            ajouter(f"requisition {numero}")
            ajouter(f"requisition n° {numero}")

        for numero in references.get("marches", []):
            numero = numero.replace(" ", "")
            ajouter(numero)
            ajouter(numero.replace("-", ""))
            ajouter(f"marche {numero}")
            ajouter(f"marche n° {numero}")
            ajouter(f"avenant {numero}")
            ajouter(f"avenant n° {numero}")

        for numero in references.get("recepisses", []):
            numero = numero.replace(" ", "")
            ajouter(numero)
            ajouter(f"recepisse {numero}")
            ajouter(f"association {numero}")

        for numero in references.get("journal_officiel", []):
            numero = numero.replace(" ", "")
            ajouter(numero)
            ajouter(f"jo {numero}")
            ajouter(f"journal officiel {numero}")

        if references.get("avis_perte"):
            ajouter("avis de perte")
            ajouter("perte du titre foncier")
            ajouter("perte du tf")

        if references.get("demande_immatriculation"):
            # "immatriculation" seul n'est PAS ajouté ici (voir
            # extraire_references_question) : mot trop courant pour servir
            # de variante de recherche référence-exacte.
            ajouter("avis de demande d immatriculation")
            ajouter("demande d immatriculation")

        return variantes

    def extraire_mots_cles(self, question):
        """
           Extrait des mots-clés simples depuis la question utilisateur.

        Cette méthode sert à compléter la recherche vectorielle avec
        une recherche par mots-clés.
        """
        mots_vides = {"quel", "quelle", "quels", "quelles", "est", "sont",
                      "les", "des", "une", "pour", "avec", "dans", "sur",
                      "par", "qui", "que", "quoi", "dont", "comment",
                      "cette", "tout", "tous", "plus", "leur", "leurs",
                      "avoir", "etre", "faire", "dire", "voir", "vouloir",
                      # Verbes génériques utilisés pour demander de quoi
                      # parle un texte ("quel décret parle de X", "de quoi
                      # traite X") : n'apportent aucun signal de recherche
                      # et, non filtrés, empêchent le mot-clé réellement
                      # discriminant ("rpi") de matcher seul avec le reste
                      # de la question (voir CorrecteurQuestion, qui
                      # normalise désormais ces questions vers "traite de").
                      "parle", "parlent", "traite", "traitent",
                      # "journal"/"officiel" désignent le corpus entier
                      # (tous les documents appartiennent au Journal
                      # Officiel) : ils n'apparaissent presque jamais dans
                      # le texte du segment lui-même (contrairement au
                      # numéro de JO, déjà géré séparément par
                      # extraire_references_question). Non filtrés, ils
                      # empêchent les vrais mots-clés discriminants de
                      # matcher en ET (constaté : "quel journal officiel "
                      # "parle de l'association geste du coeur" ne retrouve "
                      # plus le bon document, alors que la même question "
                      # avec l'abréviation "JO" fonctionnait — "JO" étant "
                      # trop court pour être gardé comme mot-clé).
                      "journal", "officiel"}
        # Normalisation du texte :
        # - uniformisation de "numéro", "n°", etc. ;
        # - normalisation des apostrophes.
        # Accents CONSERVÉS ici (contrairement à extraire_references_question
        # plus bas, qui en a besoin désaccentués pour ses regex ASCII) : ces
        # mots sont envoyés tels quels à Qdrant via MatchText, qui fait un
        # match texte EXACT sur les tokens sans repli accent-insensible côté
        # serveur — désaccentuer ici garantissait qu'aucun mot-clé accentué
        # ("arrêté", "décret", "société"...), soit l'essentiel du vocabulaire
        # juridique français, ne matchait jamais rien (vérifié directement
        # sur l'index : "arrete" -> 0 résultat, "arrêté" -> 5 résultats sur
        # le même document). La correction Groq en amont (voir
        # CorrecteurQuestion) réaccentue déjà la question avant qu'elle
        # n'arrive ici ; dans le pire cas où elle ne le ferait pas, on
        # retombe simplement sur le comportement (déjà cassé) d'avant ce
        # correctif, jamais pire.
        texte = self.normaliser_texte_question(question, supprimer_accents=False)

        # On ajoute aussi les références détectées sous forme de mots-clés.
        # Cela aide à retrouver les actes qui ont un numéro précis.
        references = self.extraire_references_question(question)
        variantes_references = self.construire_variantes_references(references)

        def _sans_accents(mot):
            """Comparaison insensible aux accents contre mots_vides
            (écrite sans accent, ex. "etre" pour "être") — seul le filtrage
            est accent-insensible, le mot gardé dans `mots` reste, lui,
            sous sa forme accentuée d'origine."""
            mot_nfd = unicodedata.normalize("NFD", mot)
            return "".join(c for c in mot_nfd if unicodedata.category(c) != "Mn")

        #on garde suelement les mots assez longs
        #et qui ne sont âs dans la liste des mots vides
        mots = [
            m for m in texte.split()
            if len(m) >= 3 and _sans_accents(m) not in mots_vides
        ]

        for variante in variantes_references:
            if variante not in mots:
                mots.append(variante)

        return mots

    def extraire_candidats_numero_acte(self, question):
        """
        Détecte des numéros d'acte plausibles dans la question
        (ex : "2017-27", "2014-634", "010048") pour tenter une
        correspondance EXACTE sur le champ numero_acte.

        Pourquoi un champ séparé plutôt que la recherche par mots-clés :
        numero_acte est un champ KEYWORD (non tokenisé). La recherche par
        mots-clés, elle, tokenise "2017-27" en deux tokens ("2017" et "27")
        à cause du tiret : n'importe quel document contenant ces deux
        fragments n'importe où (pas forcément accolés) matche alors,
        noyant le bon document dans un tas de faux positifs à égalité de
        score (constaté avec "loi n° 2017-27" et "décret n° 2009-364").
        Une correspondance exacte sur numero_acte n'a pas ce problème.

        Deux formes acceptées, volontairement plus étroites qu'un simple
        "nombre de 4 chiffres ou plus" (voir audit backend 2026-07-16) :
        1. numéro structuré avec séparateur interne (tiret/slash), ex.
           "2017-27", "2009-364" — la présence du séparateur rend la forme
           déjà distinctive, peu de risque de coïncider avec autre chose ;
        2. numéro brut tout-chiffres, mais seulement à partir de 5 chiffres
           (ex. "010048"). En dessous de ce seuil, un nombre de 4 chiffres
           dans une question est le plus souvent une année ("le budget de
           2024 ?"), un numéro de JO ou un montant, pas un numéro d'acte —
           un candidat coïncidant par hasard avec le numero_acte réel d'un
           document sans rapport écraserait alors TOUT le classement avec
           un score de 1.0 (voir plus bas), garde-fous du reranker compris
           (bypass_reranker), pour un document potentiellement hors sujet.
        """
        candidats = set()

        for correspondance in re.findall(r"\d[\d/-]*[/-][\d/-]*\d|\d{5,}", question):
            candidats.add(correspondance)
            sans_zeros = correspondance.lstrip("0")
            if sans_zeros and sans_zeros != correspondance:
                candidats.add(sans_zeros)

        return candidats

    def deviner_types_acte_par_numero(self, question):
        """
        Associe chaque numéro d'acte détecté au mot-type ("décret", "loi",
        "arrêté") que la question précise juste avant, quand c'est le cas.

        Pourquoi : le champ Qdrant numero_acte ne stocke que le numéro brut
        (ex. "2009-34"), sans le type d'acte — hors deux actes de nature
        différente peuvent partager le même numéro (ex. la LOI n° 2009-34
        et le DECRET n° 2009-34 coexistent tous les deux dans le corpus).
        Sans désambiguïsation, une correspondance exacte sur numero_acte
        mélange les chunks des deux documents à égalité de score, et le pool
        de candidats peut être dominé par le mauvais document (root-causé le
        2026-07-23 sur g0022, grand_echantillon_qui_ne_marchent_pas.json).

        Sert uniquement à filtrer EN PLUS (titre_document doit aussi
        contenir ce mot) côté RechercheDocument, jamais à la place du
        filtre numero_acte — avec repli sans ce filtre si rien ne matche,
        pour ne jamais perdre de recall sur les cas sans collision.
        """
        references = self.extraire_references_question(question)
        mapping = {}

        for numero in references.get("decrets", []):
            mapping[numero] = "décret"
        for numero in references.get("lois", []):
            mapping[numero] = "loi"
        for numero in references.get("arretes", []):
            mapping[numero] = "arrêté"

        return mapping
