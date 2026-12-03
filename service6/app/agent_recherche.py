"""
Service 6 - agent_recherche.py

Agent LangChain de recherche pour le RAG Journal Officiel du Sénégal.
Remplace l'ancien appel unique et toujours identique à Service 5
(ServiceReponse.chercher_resultats_service_5) par trois décisions
agentiques successives :

1. DÉCOMPOSITION — si la question porte sur plusieurs sujets distincts,
   elle est découpée en 1 à 2 sous-questions autonomes, chacune traitée
   séparément (voir _decomposer).

2. CHOIX DE L'OUTIL — pour chaque sous-question, le LLM choisit entre deux
   outils Service 5 (voir _choisir_outil_et_rechercher) :
   - recherche_standard : le canal mots-clés/BM25 de Service 5 porte sur la
     question elle-même (comportement par défaut de /api/search) ;
   - recherche_avec_mots_cles : le canal mots-clés porte sur des synonymes/
     mots-clés du domaine juridique/administratif fournis par le LLM.
   Service 5 fait TOUJOURS une recherche hybride (dense + mots-clés/BM25,
   fusion RRF, voir RechercheDocument.rechercher côté Service 5) : les deux
   outils ne changent donc pas "sémantique vs hybride", seulement le texte
   utilisé pour le canal mots-clés — d'où leur nom.

3. AUTO-ÉVALUATION + RETRIEVAL ITÉRATIF (corrective RAG) — le LLM juge si
   les extraits trouvés permettent réellement de répondre à la
   sous-question (pas seulement leur score de similarité). Si non, UNE
   relance est tentée (voir _rechercher_sous_question) : avec des
   mots-clés d'expansion si le premier essai n'en avait pas utilisé, sinon
   en élargissant top_k.

Les étapes 1 et 3 sont désactivables indépendamment via ACTIVER_DECOMPOSITION
et ACTIVER_RETRIEVAL_ITERATIF (config.py) sans toucher au code. ACTIVER_DECOMPOSITION
est DÉSACTIVÉE PAR DÉFAUT (voir config.py pour le détail des tests qui ont
motivé ce choix) : l'agent ne fait par défaut que le choix d'outil et
l'auto-évaluation/relance, une recherche (ou deux avec relance) par
question plutôt que par sous-question.

Toutes les décisions de l'agent utilisent MODELE_AGENT_RAPIDE (config.py),
volontairement distinct de LLM_MODELE utilisé pour la génération de la
réponse finale (voir reponse_llm.py) : ce sont des décisions de
classification courtes, un modèle plus léger/rapide suffit et ça évite de
faire peser ces appels sur le même quota Groq que la génération.

Le LLM ne choisit JAMAIS les filtres actifs (numero_jo, type_acte...) :
ils viennent du choix explicite de l'utilisateur côté widget/gateway et
sont fixés par l'appelant de rechercher(), transmis tels quels à chaque
appel Service 5 quel que soit l'outil ou la sous-question.

Ne bloque jamais : toute panne LLM (clé absente, erreur Groq, réponse
invalide) fait retomber l'étape concernée sur son comportement le plus
simple (pas de décomposition, pas de relance, choix d'outil par défaut),
jusqu'au repli final identique à avant l'agent : une recherche standard
au Service 5.
"""

import json
import os
import time
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel, Field
from langchain_core.tools import tool
from langchain_groq import ChatGroq

from config import (
    ACTIVER_DECOMPOSITION,
    ACTIVER_RETRIEVAL_ITERATIF,
    MODELE_AGENT_RAPIDE,
    SCORE_MINIMUM,
)

# Bornes appliquées à top_k avant l'appel au Service 5 (qui accepte 1..50) :
# évite qu'un LLM demande un top_k extrême, sans pour autant multiplier les
# variables de configuration pour un réglage secondaire.
TOP_K_MINIMUM = 3
TOP_K_MAXIMUM = 10
TOP_K_DEFAUT = 5

# Nombre maximum de sous-questions issues de la décomposition — borne
# volontairement basse pour garder un temps de réponse raisonnable côté
# chat (chaque sous-question peut coûter jusqu'à 3 appels Groq — choix
# d'outil, auto-évaluation, mots-clés de relance — en plus de la
# génération finale, voir _rechercher_sous_question : une seule relance
# par sous-question, jamais de boucle).
NOMBRE_MAX_SOUS_QUESTIONS = 2

# Nombre/longueur des extraits montrés au LLM pour l'auto-évaluation — pas
# besoin du texte complet ni de tous les résultats pour juger si la
# recherche a globalement abouti.
NOMBRE_EXTRAITS_EVALUATION = 5
LONGUEUR_EXTRAIT_EVALUATION = 300


def _borner_top_k(valeur):
    """
    Convertit valeur en entier compris entre TOP_K_MINIMUM et TOP_K_MAXIMUM.

    Le LLM choisit top_k librement (voir les outils dans
    _choisir_outil_et_rechercher) : cette fonction protège juste contre une
    valeur absurde (texte, nombre négatif, très grand nombre...) avant de
    l'envoyer au Service 5. Toute valeur illisible retombe sur TOP_K_DEFAUT
    plutôt que de faire échouer l'appel.
    """
    try:
        valeur = int(valeur)
    except (TypeError, ValueError):
        return TOP_K_DEFAUT
    return max(TOP_K_MINIMUM, min(TOP_K_MAXIMUM, valeur))




# Les deux classes suivantes ne sont PAS les schémas d'entrée/sortie d'une
# route HTTP (contrairement à app/schemas.py) : ce sont les formats de
# réponse qu'on impose au LLM via with_structured_output (voir _decomposer
# et _resultats_suffisants). LangChain force le LLM à répondre dans EXACTEMENT
# cette forme (un appel de "tool" caché côté Groq), au lieu de lui demander
# du texte libre puis d'essayer de le parser à la main — plus fiable que de
# parser un JSON généré librement par le LLM.

class _Decomposition(BaseModel):
    """Sortie structurée de l'étape de décomposition, voir _decomposer."""

    sous_questions: List[str] = Field(
        description=(
            "1 à 2 sous-questions autonomes et complètes, en français. "
            "Si la question ne porte que sur un seul sujet, renvoyer une "
            "liste contenant uniquement la question d'origine, inchangée."
        )
    )


class _Evaluation(BaseModel):
    """Sortie structurée de l'étape d'auto-évaluation, voir _resultats_suffisants."""

    suffisant: bool = Field(
        description=(
            "True si les extraits fournis permettent réellement de "
            "répondre à la question posée, False s'ils sont hors sujet, "
            "trop vagues ou insuffisants."
        )
    )


class AgentRecherche:
    """
    Choisit et exécute la stratégie de recherche Service 5 pour une
    question donnée. Voir l'en-tête du fichier pour le détail des trois
    étapes (décomposition, choix d'outil, auto-évaluation/itération).
    """

    def __init__(self, url_service_recherche=None, modele=MODELE_AGENT_RAPIDE):
        # url_service_recherche : permet de forcer une autre adresse dans
        # les tests (voir eval/) ; en usage normal, on prend la même
        # variable d'environnement que le reste du service.
        self.url_service_recherche = url_service_recherche or os.getenv(
            "URL_SERVICE_RECHERCHE",
            "http://service-5-recherche:8005",
        )
        # modele : MODELE_AGENT_RAPIDE par défaut (voir config.py), pas
        # LLM_MODELE — ce n'est PAS le modèle qui rédige la réponse finale
        # (voir reponse_llm.py), seulement celui qui prend les décisions de
        # recherche ci-dessous.
        self.modele = modele

        api_key = os.getenv("GROQ_API_KEY")

        if api_key is None or api_key.strip() == "":
            # Pas de clé Groq : l'agent ne peut raisonner à aucune des
            # trois étapes, on retombe systématiquement sur la recherche
            # standard (voir rechercher() ci-dessous), comme le reste du
            # Service 6 en mode sans LLM.
            self.llm = None
        else:
            self.llm = ChatGroq(
                model=self.modele,
                api_key=api_key,
                temperature=0,
                timeout=30.0,
            )

    # ------------------------------------------------------------------
    # Appel HTTP à Service 5
    # ------------------------------------------------------------------

    def _appeler_service_5(
        self,
        question: str,
        top_k: int = TOP_K_DEFAUT,
        mots_cles_expansion: Optional[str] = None,
        filtres: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Appel HTTP direct à POST /api/search du Service 5.

        C'est le SEUL endroit du fichier qui parle réellement à Service 5 :
        les deux outils (_choisir_outil_et_rechercher), la relance
        (_rechercher_sous_question) et le repli final (rechercher) passent
        tous par cette méthode, juste avec des arguments différents.
        """
        payload: Dict[str, Any] = {
            "question": question,
            "top_k": _borner_top_k(top_k),
        }

        # mots_cles_expansion et filtres sont optionnels côté Service 5
        # (voir RequeteRecherche dans service-5/app/schemas.py) : on
        # n'ajoute la clé au payload que si elle a une valeur, plutôt que
        # d'envoyer explicitement None/vide.
        if mots_cles_expansion:
            payload["mots_cles_expansion"] = mots_cles_expansion

        if filtres:
            payload["filtres"] = filtres

        donnees = json.dumps(payload, ensure_ascii=False).encode("utf-8")

        requete = urllib.request.Request(
            url=f"{self.url_service_recherche}/api/search",
            data=donnees,
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        # Pas de try/except ici volontairement : cette méthode peut lever
        # une exception (timeout, 4xx/5xx de Service 5...), et c'est
        # justement ce que les appelants attendent pour déclencher LEUR
        # propre repli (voir les try/except dans _choisir_outil_et_rechercher,
        # _rechercher_sous_question, etc.) — mutualiser la gestion d'erreur
        # ici masquerait à l'appelant qu'un repli a eu lieu.
        with urllib.request.urlopen(requete, timeout=60) as reponse_http:
            reponse_json = json.loads(reponse_http.read().decode("utf-8"))

        return reponse_json.get("resultats", [])

    # ------------------------------------------------------------------
    # Étape 1 : décomposition
    # ------------------------------------------------------------------

    def _decomposer(self, question: str) -> List[str]:
        """
        Découpe la question en sous-questions autonomes si elle porte sur
        plusieurs sujets distincts. Renvoie [question] si la décomposition
        est désactivée, indisponible (pas de LLM) ou échoue — jamais
        d'erreur remontée à l'appelant.
        """
        if self.llm is None or not ACTIVER_DECOMPOSITION:
            return [question]

        debut = time.time()

        instructions = (
            "Tu analyses une question posée à un assistant qui répond à "
            "partir du Journal Officiel du Sénégal. La grande majorité des "
            "questions ne portent que sur UN seul sujet, même quand elles "
            "citent un texte précis (ex. 'Selon l'article X du décret Y, "
            "...' est TOUJOURS une seule question, jamais deux) : dans ce "
            "cas très fréquent, renvoie une liste contenant UNIQUEMENT la "
            "question d'origine, mot pour mot, sans la reformuler ni la "
            "raccourcir. Ne découpe QUE si la question combine explicitement "
            "au moins deux demandes vraiment indépendantes, qui auraient pu "
            "être posées séparément sans perdre de sens (ex. une démarche ET "
            "une question de taxation sans lien direct). Dans le doute, ne "
            "découpe pas."
        )

        try:
            # with_structured_output(_Decomposition) : le LLM DOIT renvoyer
            # un objet _Decomposition valide (voir plus haut) — pas besoin
            # de parser du JSON à la main ni de valider sa forme, LangChain
            # s'en charge et lève une exception si le LLM échoue à produire
            # cette forme (rattrapée par le except ci-dessous).
            structure = self.llm.with_structured_output(_Decomposition)
            resultat = structure.invoke(
                [
                    {"role": "system", "content": instructions},
                    {"role": "user", "content": question},
                ]
            )

            # Nettoyage défensif : on ne fait pas confiance aveuglément au
            # LLM. sq.strip() élimine les sous-questions vides/blanches
            # qu'il pourrait renvoyer, et la troncature à
            # NOMBRE_MAX_SOUS_QUESTIONS protège le budget de temps/appels
            # Groq même si le LLM ignore la consigne "1 à 2".
            sous_questions = [
                sq.strip()
                for sq in (resultat.sous_questions or [])
                if sq and sq.strip()
            ]
            sous_questions = sous_questions[:NOMBRE_MAX_SOUS_QUESTIONS]

            print(
                f"[AGENT] décomposition ({time.time() - debut:.2f}s) -> "
                f"{sous_questions or [question]}",
                flush=True,
            )

            return sous_questions or [question]

        except Exception as erreur:
            print(
                "Erreur pendant la décomposition de la question par l'agent :",
                erreur,
                flush=True,
            )
            return [question]

    # ------------------------------------------------------------------
    # Étape 2 : choix de l'outil
    # ------------------------------------------------------------------

    def _choisir_outil_et_rechercher(
        self,
        question: str,
        filtres_effectifs: Dict[str, Any],
    ) -> Tuple[List[Dict[str, Any]], Optional[str]]:
        """
        Fait choisir un outil de recherche par le LLM et l'exécute une
        seule fois. Renvoie (resultats, nom_outil) ; nom_outil vaut None
        si l'agent n'a pas pu choisir/exécuter d'outil (repli sur une
        recherche standard).
        """
        # resultats_captures : LangChain ne renvoie au LLM que ce que
        # l'outil retourne EN TEXTE (ex. "5 segment(s) trouvé(s)."), pas les
        # résultats structurés eux-mêmes — le LLM n'a pas besoin de relire
        # les segments, seulement de savoir que la recherche a fonctionné.
        # Cette liste, capturée par fermeture (closure) dans les outils
        # ci-dessous, est notre façon de récupérer les VRAIS résultats
        # Python après l'appel du LLM.
        resultats_captures: List[Dict[str, Any]] = []
        # Même principe pour retenir QUEL outil a été exécuté (utile à
        # _rechercher_sous_question pour choisir la stratégie de relance).
        # outils/outils_par_nom et resultats_captures sont recréés à CHAQUE
        # appel de cette méthode plutôt que définis une fois dans __init__ :
        # sinon, deux requêtes FastAPI traitées en même temps partageraient
        # la même liste mutable et mélangeraient leurs résultats.
        outil_execute: Dict[str, Optional[str]] = {"nom": None}

        # Les deux fonctions ci-dessous sont les OUTILS que le LLM peut
        # choisir d'appeler. Le décorateur @tool les transforme en objets
        # LangChain que bind_tools() peut proposer au LLM ; c'est leur
        # DOCSTRING (pas les commentaires Python) qui est envoyée au LLM
        # comme description de l'outil — c'est ce texte-là, autant que le
        # nom de la fonction, qui lui permet de choisir entre les deux.
        @tool
        def recherche_standard(top_k: int = TOP_K_DEFAUT) -> str:
            """Recherche dans le Journal Officiel du Sénégal. À utiliser
            pour une question en langage courant, sans terme juridique/
            administratif précis, sigle ou numéro d'article à faire
            correspondre mot pour mot.
            top_k : nombre de segments à récupérer (entre 3 et 10)."""
            # question et filtres_effectifs viennent de la fermeture
            # (closure) sur les paramètres de _choisir_outil_et_rechercher :
            # le LLM ne les fournit PAS lui-même, il ne choisit que top_k.
            resultats = self._appeler_service_5(
                question,
                top_k=top_k,
                filtres=filtres_effectifs or None,
            )
            resultats_captures.extend(resultats)
            outil_execute["nom"] = "recherche_standard"
            # Ce texte est ce que le LLM "voit" comme résultat de l'appel
            # (voir le commentaire sur resultats_captures plus haut) — les
            # vrais résultats sont déjà dans resultats_captures à ce stade.
            return f"{len(resultats)} segment(s) trouvé(s)."

        @tool
        def recherche_avec_mots_cles(mots_cles_expansion: str, top_k: int = TOP_K_DEFAUT) -> str:
            """Recherche dans le Journal Officiel du Sénégal, renforcée
            par des mots-clés. À utiliser quand la question contient un
            terme juridique/administratif précis, un sigle, un numéro
            d'article, ou un mot rare qu'une recherche en langage courant
            risque de mal faire correspondre.
            mots_cles_expansion : mots-clés et synonymes en français
            (vocabulaire juridique/administratif sénégalais) à utiliser
            pour la recherche par mots-clés, séparés par des espaces.
            top_k : nombre de segments à récupérer (entre 3 et 10)."""
            # Ici, contrairement à recherche_standard, mots_cles_expansion
            # EST fourni par le LLM (c'est tout l'intérêt de cet outil) :
            # question et filtres_effectifs restent fixés par la fermeture.
            resultats = self._appeler_service_5(
                question,
                top_k=top_k,
                mots_cles_expansion=mots_cles_expansion,
                filtres=filtres_effectifs or None,
            )
            resultats_captures.extend(resultats)
            outil_execute["nom"] = "recherche_avec_mots_cles"
            return f"{len(resultats)} segment(s) trouvé(s)."

        outils = [recherche_standard, recherche_avec_mots_cles]
        # outil.name : nom généré automatiquement par @tool à partir du nom
        # de la fonction Python ("recherche_standard", etc.) — c'est ce nom
        # que le LLM renvoie dans appel["name"] plus bas pour dire lequel il
        # a choisi.
        outils_par_nom = {outil.name: outil for outil in outils}

        instructions = (
            "Tu choisis l'outil de recherche à utiliser pour retrouver des "
            "passages pertinents dans le Journal Officiel du Sénégal, afin "
            "de répondre à la question d'un utilisateur. Appelle EXACTEMENT "
            "un outil, une seule fois. Ne réponds jamais toi-même à la "
            "question : ton seul rôle est de choisir l'outil et ses "
            "arguments."
        )

        debut = time.time()

        try:
            # bind_tools() n'exécute rien : il informe le LLM que ces deux
            # outils existent (via leurs docstrings). C'est invoke()
            # juste après qui envoie réellement la requête à Groq ; la
            # réponse contient la DÉCISION du LLM (reponse.tool_calls),
            # mais n'exécute toujours aucun outil — l'exécution se fait
            # nous-mêmes juste en dessous, avec outil.invoke(appel["args"]).
            llm_avec_outils = self.llm.bind_tools(outils)
            reponse = llm_avec_outils.invoke(
                [
                    {"role": "system", "content": instructions},
                    {"role": "user", "content": question},
                ]
            )
            duree_decision = time.time() - debut

            # tool_calls : liste des outils que le LLM a décidé d'appeler,
            # chacun sous la forme {"name": ..., "args": {...}, "id": ...}.
            # Vide si le LLM n'a choisi aucun outil (répond directement en
            # texte à la place, ce qu'on lui a pourtant interdit dans les
            # instructions ci-dessus) — dans ce cas le repli plus bas
            # (recherche standard "en dur") prend le relais.
            appels = getattr(reponse, "tool_calls", None) or []
            print(
                f"[AGENT] choix d'outil ({duree_decision:.2f}s) -> "
                f"{[appel.get('name') for appel in appels] or 'aucun outil choisi'}",
                flush=True,
            )

            # Un seul outil est réellement exécuté même si le LLM en
            # renvoie plusieurs par erreur (l'instruction lui demande un
            # seul appel) : le rôle de cette étape est un choix, pas une
            # boucle de recherches multiples. appels[:1] : on ne regarde
            # que le premier, les éventuels suivants sont ignorés.
            for appel in appels[:1]:
                # outils_par_nom.get(...) plutôt qu'un accès direct : si le
                # LLM invente un nom d'outil qui n'existe pas (rare mais
                # possible), outil vaut None et on ne fait rien plutôt que
                # de lever une KeyError — le repli plus bas prend le relais.
                outil = outils_par_nom.get(appel["name"])
                if outil is not None:
                    # C'est CET appel qui exécute réellement _appeler_service_5
                    # (voir le corps des outils plus haut) et remplit
                    # resultats_captures.
                    outil.invoke(appel["args"])

            print(
                f"[AGENT] recherche exécutée ({time.time() - debut:.2f}s total) -> "
                f"{len(resultats_captures)} résultat(s)",
                flush=True,
            )

        except Exception as erreur:
            print(
                "Erreur pendant le choix de l'outil de recherche par l'agent :",
                erreur,
                flush=True,
            )

        if resultats_captures:
            return resultats_captures, outil_execute["nom"]

        # resultats_captures vide : soit l'appel LLM a levé une exception
        # (voir except ci-dessus), soit le LLM n'a choisi aucun outil, soit
        # l'outil choisi n'existait pas. Dans tous les cas, on ne renvoie
        # jamais une liste vide sans avoir essayé une recherche : repli sur
        # une recherche standard "en dur" (nom_outil=None signale à
        # l'appelant qu'aucun outil n'a réellement été choisi).
        return (
            self._appeler_service_5(question, filtres=filtres_effectifs or None),
            None,
        )

    # ------------------------------------------------------------------
    # Étape 3 : auto-évaluation + retrieval itératif
    # ------------------------------------------------------------------

    def _resultats_suffisants(self, question: str, resultats: List[Dict[str, Any]]) -> bool:
        """
        Juge si les extraits trouvés permettent réellement de répondre à
        la question — pas seulement s'ils dépassent le score minimum
        (SCORE_MINIMUM mesure une similarité vectorielle, pas une garantie
        de pertinence sémantique).

        Repli sur le critère par score si le LLM n'est pas disponible ou
        que l'appel échoue, plutôt que de bloquer sur cette étape.
        """
        # Résultats vides : inutile de demander au LLM, la réponse est
        # évidemment non.
        if not resultats:
            return False

        # Sans LLM, le seul signal disponible est le score de similarité
        # vectorielle déjà calculé par Service 5 — moins fiable qu'un
        # jugement sémantique (voir la docstring ci-dessus), mais mieux que
        # rien.
        if self.llm is None:
            return any(
                float(resultat.get("score", 0)) >= SCORE_MINIMUM
                for resultat in resultats
            )

        debut = time.time()

        try:
            # On ne montre au LLM que les NOMBRE_EXTRAITS_EVALUATION
            # meilleurs résultats, tronqués à LONGUEUR_EXTRAIT_EVALUATION
            # caractères chacun : juger "est-ce que ça répond globalement à
            # la question ?" ne demande pas de relire le texte intégral de
            # chaque segment, et un prompt plus court coûte moins de tokens
            # et répond plus vite.
            extraits = "\n\n".join(
                f"Extrait {i + 1} (score {resultat.get('score')}) : "
                f"{(resultat.get('texte') or '')[:LONGUEUR_EXTRAIT_EVALUATION]}"
                for i, resultat in enumerate(resultats[:NOMBRE_EXTRAITS_EVALUATION])
            )

            instructions = (
                "Tu évalues si des extraits du Journal Officiel du Sénégal "
                "permettent de répondre à une question. Réponds par "
                "l'insuffisance UNIQUEMENT si les extraits sont hors sujet, "
                "trop vagues, ou ne contiennent clairement pas l'information "
                "demandée — dans le doute, considère qu'ils sont suffisants."
            )

            # Même mécanisme que dans _decomposer : with_structured_output
            # force un True/False propre (_Evaluation.suffisant), pas une
            # phrase en langage naturel qu'il faudrait interpréter.
            structure = self.llm.with_structured_output(_Evaluation)
            resultat_evaluation = structure.invoke(
                [
                    {"role": "system", "content": instructions},
                    {
                        "role": "user",
                        "content": f"Question : {question}\n\nExtraits trouvés :\n{extraits}",
                    },
                ]
            )

            print(
                f"[AGENT] auto-évaluation ({time.time() - debut:.2f}s) -> "
                f"suffisant={resultat_evaluation.suffisant}",
                flush=True,
            )

            return bool(resultat_evaluation.suffisant)

        except Exception as erreur:
            print(
                "Erreur pendant l'auto-évaluation des résultats par l'agent :",
                erreur,
                flush=True,
            )
            return any(
                float(resultat.get("score", 0)) >= SCORE_MINIMUM
                for resultat in resultats
            )

    def _generer_mots_cles_expansion(self, question: str) -> Optional[str]:
        """
        Génère des mots-clés/synonymes du domaine juridique/administratif
        sénégalais pour une relance en recherche_avec_mots_cles, quand le
        premier essai (recherche_standard) n'a pas suffi. Renvoie None si
        indisponible ou en cas d'échec (la relance retombe alors sur
        recherche_standard, voir _rechercher_sous_question).
        """
        try:
            instructions = (
                "Extrais 3 à 8 mots-clés et synonymes en français (vocabulaire "
                "juridique/administratif sénégalais) qui aideraient une "
                "recherche par mots-clés à retrouver le passage du Journal "
                "Officiel répondant à cette question. Réponds uniquement par "
                "les mots-clés séparés par des espaces, sans phrase."
            )
            # Pas de with_structured_output ici, contrairement aux deux
            # autres appels LLM du fichier : on veut juste du texte libre
            # (les mots-clés eux-mêmes), pas un objet structuré — self.llm.invoke
            # renvoie un message dont .content est ce texte.
            reponse = self.llm.invoke(
                [
                    {"role": "system", "content": instructions},
                    {"role": "user", "content": question},
                ]
            )
            texte = (reponse.content or "").strip()
            # None (pas chaîne vide) si le LLM ne renvoie rien d'exploitable :
            # _appeler_service_5 traite mots_cles_expansion=None comme
            # "absent" (voir son "if mots_cles_expansion:"), donc la relance
            # repart sur le comportement de recherche_standard plutôt que
            # d'envoyer une chaîne vide à Service 5.
            return texte or None

        except Exception as erreur:
            print(
                "Erreur pendant la génération de mots-clés d'expansion :",
                erreur,
                flush=True,
            )
            return None

    def _rechercher_sous_question(
        self,
        sous_question: str,
        filtres_effectifs: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        """
        Recherche les segments pertinents pour UNE sous-question : premier
        essai via choix d'outil, puis auto-évaluation et, si besoin, une
        seule relance (voir l'en-tête du fichier pour la stratégie de
        relance selon l'outil du premier essai).
        """
        # Premier essai : toujours exécuté, même si ACTIVER_RETRIEVAL_ITERATIF
        # est désactivé (dans ce cas on s'arrête juste après, sans évaluer
        # ni relancer).
        resultats, nom_outil = self._choisir_outil_et_rechercher(
            sous_question, filtres_effectifs
        )

        if not ACTIVER_RETRIEVAL_ITERATIF:
            return resultats

        # Chemin heureux : le premier essai suffit déjà, pas de relance.
        # C'est le cas le plus fréquent en pratique (voir les tests
        # manuels du 2026-08-04, tous "suffisant=True" au premier essai).
        if self._resultats_suffisants(sous_question, resultats):
            return resultats

        print(
            f"[AGENT] relance déclenchée pour '{sous_question}' "
            f"(1er outil : {nom_outil or 'repli'})",
            flush=True,
        )

        try:
            # La stratégie de relance dépend de CE QUI a déjà été essayé,
            # pour ne pas répéter deux fois la même recherche :
            if nom_outil == "recherche_avec_mots_cles":
                # Des mots-clés d'expansion ont déjà été essayés : les
                # réessayer ne changerait rien. On élargit plutôt le net en
                # augmentant top_k (jusqu'à TOP_K_MAXIMUM), sans mots-clés
                # cette fois (repli sur le canal mots-clés = question brute).
                resultats_relance = self._appeler_service_5(
                    sous_question,
                    top_k=TOP_K_MAXIMUM,
                    filtres=filtres_effectifs or None,
                )
            else:
                # Le premier essai était recherche_standard (ou le repli
                # "aucun outil choisi") : on tente cette fois des mots-clés
                # d'expansion générés spécifiquement pour cette relance,
                # en plus d'élargir top_k.
                mots_cles = self._generer_mots_cles_expansion(sous_question)
                resultats_relance = self._appeler_service_5(
                    sous_question,
                    top_k=TOP_K_MAXIMUM,
                    mots_cles_expansion=mots_cles,
                    filtres=filtres_effectifs or None,
                )
        except Exception as erreur:
            print(
                "Erreur pendant la relance de recherche de l'agent :",
                erreur,
                flush=True,
            )
            return resultats

        # Garde la relance seulement si elle apporte au moins autant de
        # résultats que le premier essai ; sinon garde le premier essai
        # plutôt qu'une relance qui aurait fait pire.
        return resultats_relance if len(resultats_relance) >= len(resultats) else resultats

    # ------------------------------------------------------------------
    # Point d'entrée
    # ------------------------------------------------------------------

    def rechercher(
        self,
        question: str,
        filtres: Optional[Dict[str, Any]] = None,
        type_document: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        Récupère les segments pertinents pour la question, en laissant
        l'agent décomposer la question, choisir l'outil de recherche et,
        si besoin, relancer une recherche insuffisante (voir l'en-tête du
        fichier pour le détail des trois étapes).

        filtres et type_document viennent de l'appelant (gateway) et sont
        toujours transmis tels quels au Service 5, pour chaque
        sous-question et quel que soit l'outil choisi.
        """
        debut_total = time.time()

        # dict(filtres or {}) : copie défensive, pour ne jamais modifier en
        # place le dictionnaire filtres appartenant à l'appelant (service.py)
        # en y ajoutant éventuellement type_document juste après.
        filtres_effectifs = dict(filtres or {})
        if type_document and "type_document" not in filtres_effectifs:
            filtres_effectifs["type_document"] = type_document

        # Sans LLM (pas de GROQ_API_KEY), aucune des trois étapes n'est
        # possible : on court-circuite tout de suite vers une recherche
        # standard, sans même essayer _decomposer (qui vérifie aussi
        # self.llm is None, mais autant éviter l'appel pour rien).
        if self.llm is None:
            return self._appeler_service_5(
                question,
                filtres=filtres_effectifs or None,
            )

        # sous_questions vaut [question] si la décomposition est
        # désactivée/échoue (voir _decomposer) : la boucle ci-dessous fait
        # alors une seule itération, sur la question complète.
        sous_questions = self._decomposer(question)

        # Agrégation par chunk_id : une sous-question peut retrouver le
        # même segment qu'une autre, on ne le garde qu'une fois (le
        # meilleur score des deux).
        resultats_par_cle: Dict[Any, Dict[str, Any]] = {}

        for sous_question in sous_questions:
            for resultat in self._rechercher_sous_question(sous_question, filtres_effectifs):
                # chunk_id identifie un segment de façon stable côté Qdrant
                # (voir Service 4/indexation) : deux sous-questions qui
                # retrouvent le même segment ne doivent compter qu'une fois.
                # id(resultat) en repli si jamais chunk_id manque (ne
                # devrait pas arriver, mais évite un cle=None qui
                # fusionnerait à tort tous les résultats sans chunk_id).
                cle = resultat.get("chunk_id") or id(resultat)
                existant = resultats_par_cle.get(cle)
                # On garde la version avec le meilleur score si le même
                # chunk_id apparaît via deux sous-questions différentes.
                if existant is None or float(resultat.get("score", 0)) > float(
                    existant.get("score", 0)
                ):
                    resultats_par_cle[cle] = resultat

        resultats_agreges = list(resultats_par_cle.values())

        print(
            f"[AGENT] rechercher() terminé ({time.time() - debut_total:.2f}s total) -> "
            f"{len(resultats_agreges)} résultat(s) agrégé(s)",
            flush=True,
        )

        if resultats_agreges:
            return resultats_agreges

        # Repli final : aucune sous-question n'a rien trouvé (corpus vide
        # sur ce sujet, filtres trop restrictifs...) -> une dernière
        # recherche standard sur la question complète d'origine (pas sur
        # une sous-question), comportement identique à avant l'introduction
        # de l'agent. Le reste du pipeline (filtrer_resultats_utiles,
        # generer_reponse_locale côté reponse_llm.py) sait déjà gérer une
        # liste de résultats vide en répondant "information introuvable".
        return self._appeler_service_5(
            question,
            filtres=filtres_effectifs or None,
        )
