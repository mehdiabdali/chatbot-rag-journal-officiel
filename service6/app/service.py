"""
Service 6 - service.py

Ce fichier contient la couche applicative du Service 6.

Son rôle est d'orchestrer toute la génération de réponse :

1. recevoir la question utilisateur ;
2. vérifier si des résultats de recherche sont déjà fournis ;
3. si aucun résultat n'est fourni, appeler le Service 5 ;
4. filtrer les résultats utiles selon le score minimum ;
5. envoyer les résultats filtrés au générateur LLM ;
6. récupérer la réponse générée ;
7. décider si les sources doivent être affichées ou non ;
8. renvoyer le JSON final à l'API FastAPI.

Ce fichier fait donc le lien entre :
- main.py : qui reçoit la requête HTTP ;
- reponse_llm.py : qui construit le contexte, le prompt et appelle le LLM ;
- Service 5 : qui fait la recherche vectorielle dans Qdrant.
"""

from typing import Any, Dict, List, Optional

try:
    # Import utilisé lorsque le projet est lancé comme package Python.
    from .reponse_llm import ReponseLLM
    from .agent_recherche import AgentRecherche
except ImportError:
    # Import de secours si le fichier est lancé directement.
    from reponse_llm import ReponseLLM
    from agent_recherche import AgentRecherche


class ServiceReponse:
    """
    Classe principale de la couche applicative du Service 6.

    Elle ne construit pas directement le prompt LLM.
    Elle organise plutôt les différentes étapes :

    - appel éventuel au Service 5 ;
    - filtrage des résultats ;
    - appel au générateur de réponse ;
    - gestion finale des sources.

    C'est ici qu'on peut comprendre pourquoi :
    - le chatbot peut afficher des sources ;
    - les sources peuvent être supprimées si la réponse indique que l'information est introuvable ;
    - le Service 6 dépend fortement des résultats envoyés par le Service 5.
    """

    def __init__(self):
        """
        Initialise le Service 6.

        self.generateur :
        - instance de ReponseLLM ;
        - responsable de la construction du contexte, du prompt et de l'appel au LLM.

        self.agent_recherche :
        - instance de AgentRecherche ;
        - choisit et appelle l'outil de recherche Service 5 le plus adapté
          à la question (recherche sémantique simple, ou hybride avec
          mots-clés), au lieu d'un appel toujours identique.
        """
        self.generateur = ReponseLLM()
        self.agent_recherche = AgentRecherche()

    def chercher_resultats_service_5(
        self,
        question: str,
        type_document: Optional[str] = None,
        filtres: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Récupère les segments pertinents pour la question auprès du
        Service 5, via l'agent de recherche (voir AgentRecherche) qui
        choisit lui-même l'outil à utiliser.

        Entrée :
        - question : question utilisateur ;
        - type_document : filtre optionnel, par exemple "annonce" ou "texte_normatif" ;
        - filtres : filtres actifs (numero_jo, type_acte...), transmis tels
          quels au Service 5 quel que soit l'outil choisi par l'agent.

        Sortie :
        - une liste de résultats de recherche ;
        - chaque résultat correspond normalement à un segment proche de la question.
        """
        return self.agent_recherche.rechercher(
            question=question,
            filtres=filtres,
            type_document=type_document,
        )

    def corriger(
        self,
        question: str,
        historique: Optional[List[Dict[str, str]]] = None,
    ) -> Dict[str, Any]:
        """
        Corrige l'orthographe/les accents d'une question via le LLM, sans
        lancer de recherche. Exposée en tant que route dédiée (/api/corriger)
        pour que la gateway puisse corriger la question AVANT d'appeler le
        Service 5, plutôt que de dépendre du chemin de secours interne du
        Service 6 (voir generer() ci-dessous, qui n'appelle le Service 5
        lui-même que si aucun résultat n'est fourni par l'appelant).

        Si historique est fourni, le même appel reformule aussi les
        questions de suivi ("et l'article 12 ?") en question autonome,
        en s'appuyant sur les tours précédents de la discussion (voir
        ReponseLLM.corriger_question).
        """
        analyse = self.generateur.corriger_question(
            question=question,
            historique=historique,
            retourner_analyse=True)
        return {
            "question": question,
            "question_corrigee": analyse["question_corrigee"],
            "question_trop_vague": analyse["question_trop_vague"]
        }

    def generer(
        self,
        question: str,
        resultats: Optional[List[Dict[str, Any]]] = None,
        type_document: Optional[str] = None,
        filtres: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Génère la réponse finale du Service 6.

        Entrée :
        - question : question utilisateur ;
        - resultats : résultats déjà disponibles, éventuellement envoyés par un autre service ;
        - type_document : filtre optionnel utilisé si le Service 6 doit appeler le Service 5.
        - filtres : filtres actifs sur la recherche (numero_jo, type_acte...),
          envoyés par la gateway (voir gateway/main.py). Ne sert pas à
          filtrer ici (déjà fait par le Service 5) : sert seulement à
          préciser le message "information introuvable" quand un filtre
          actif explique l'absence de résultat (voir ReponseLLM.generer_reponse_locale).

        Étapes :
        1. sécuriser la liste des résultats ;
        2. appeler le Service 5 si aucun résultat n'est fourni ;
        3. filtrer les résultats selon le score minimum ;
        4. générer une réponse avec le LLM ;
        5. vérifier si la réponse indique que l'information est introuvable ;
        6. renvoyer ou supprimer les sources selon le résultat.

        Point important :
        C'est ici que les sources sont conservées ou supprimées.
        Si le LLM répond que l'information n'a pas été trouvée,
        alors le service renvoie une liste de sources vide.
        """

        # 1. et 2. None et [] doivent rester distincts (voir le commentaire sur
        # RequeteChat.resultats dans schemas.py) : None veut dire "pas encore
        # cherché, cherche toi-même", [] veut dire "recherche déjà faite (par
        # la gateway, avec ses filtres), rien de pertinent trouvé". Un ancien
        # "resultats = resultats or []" suivi de "if len(resultats) == 0"
        # confondait les deux cas et relançait une recherche SANS filtres dès
        # que la recherche filtrée ne trouvait rien — ce qui annulait
        # silencieusement les filtres envoyés par le front/la gateway.
        if resultats is None:
            try:
                resultats = self.chercher_resultats_service_5(
                    question=question,
                    type_document=type_document,
                    filtres=filtres,
                )
            except Exception as erreur:
                # Si le Service 5 ne répond pas ou plante,
                # on affiche l'erreur dans les logs et on continue avec une liste vide.
                print("Erreur pendant l'appel au Service 5 :", erreur)
                resultats = []

        # 3. On applique le même filtrage que celui utilisé par le LLM.
        # Cela évite de garder dans les sources finales des résultats trop faibles.
        sources_utiles = self.generateur.filtrer_resultats_utiles(resultats)

        # 4. On génère la réponse uniquement avec les sources utiles.
        # Le LLM ne doit donc recevoir que les segments filtrés.
        #
        # generer_reponse renvoie aussi indice_extrait_cite : le numéro de
        # l'extrait que le LLM indique avoir réellement utilisé. C'est
        # nécessaire car plusieurs extraits peuvent avoir un score de
        # pertinence identique (ex-aequo côté Service 5) sans être
        # également pertinents pour la question posée : sans cette
        # indication, on ne peut pas savoir lequel des sources_utiles a
        # vraiment fondé la réponse, et on risquerait d'afficher comme
        # source un extrait ex-aequo mais hors sujet.
        reponse, indice_extrait_cite, portee_generale = self.generateur.generer_reponse(
            question=question,
            resultats=sources_utiles,
            filtres=filtres,
        )

        # 5. Si la réponse indique que l'information est introuvable, ou que
        # Groq n'a pas pu être appelé du tout (limite de débit, question
        # trop complexe), alors on ne doit renvoyer aucune source dans le
        # JSON final.
        #
        # Cette condition est importante pour éviter le problème :
        # "le chatbot dit qu'il n'a pas trouvé l'information (ou affiche une
        # erreur), mais affiche quand même des sources" — dans le cas d'une
        # erreur Groq, ces sources n'ont jamais été vérifiées par le LLM,
        # elles viennent juste du Service 5 et peuvent être hors sujet.
        if (
            self.generateur.reponse_indique_information_introuvable(reponse)
            or self.generateur.reponse_est_erreur_groq(reponse)
        ):
            sources_finales = []
        elif (
            indice_extrait_cite is not None
            and 1 <= indice_extrait_cite <= len(sources_utiles)
        ):
            # Le LLM a cité un extrait précis : on ne renvoie que celui-là,
            # plutôt que le premier de la liste triée (potentiellement
            # ex-aequo et sans rapport avec la réponse donnée).
            sources_finales = [sources_utiles[indice_extrait_cite - 1]]
        else:
            # Marqueur absent ou invalide (réponse locale, erreur Groq,
            # numéro hors limites...) : on retombe sur le comportement
            # précédent plutôt que de perdre les sources.
            sources_finales = sources_utiles

        # 6. Réponse finale renvoyée à FastAPI.
        #
        # portee_generale est transmis tel quel (True/False/None) : c'est la
        # gateway qui décide quoi en faire pour la navigation PDF (voir
        # Backend/gateway/main.py) — le Service 6 se contente de relayer ce
        # que le LLM a indiqué via le marqueur PORTEE.
        return {
            "message": "Réponse générée avec succès.",
            "question": question,
            "reponse": reponse,
            "nombre_sources": len(sources_finales),
            "sources": sources_finales,
            "portee_generale": portee_generale,
        }