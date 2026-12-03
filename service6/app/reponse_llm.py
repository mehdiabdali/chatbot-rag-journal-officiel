"""
Service 6 - reponse_llm.py

Ce fichier orchestre la génération de réponse : il ne construit plus
lui-même le contexte/les prompts, ne corrige plus la question et ne
détaille plus les erreurs Groq — ce travail est délégué à des modules
dédiés (voir plus bas) — mais reste le point d'entrée qui enchaîne toutes
ces étapes pour produire la réponse finale.

Rôle principal :
- recevoir la question utilisateur ;
- recevoir les segments récupérés par le Service 5 ;
- filtrer les segments selon leur score ;
- déléguer la construction du contexte/prompt à ConstructeurPrompt ;
- appeler le modèle LLM via Groq si une clé API est disponible ;
- générer une réponse locale de secours si Groq n'est pas disponible ;
- déléguer la détection d'erreurs Groq (limite de débit, question trop
  complexe) à GestionnaireErreursGroq ;
- déléguer le nettoyage/l'analyse de la réponse à PostTraitementReponse ;
- déléguer la correction/reformulation de la question à CorrecteurQuestion.

Notions importantes :
- LLM : modèle de langage qui génère une réponse en texte.
- Prompt : message envoyé au LLM pour lui expliquer quoi faire.
- Contexte : extraits de documents envoyés au LLM pour répondre.
- Hallucination : cas où le LLM invente une réponse non présente dans les documents.
- Score : score de similarité venant du Service 5, utilisé pour garder les meilleurs segments.
- Sources : segments/documentations utilisés pour justifier la réponse finale.

Ce fichier est très important pour comprendre :
- pourquoi le chatbot peut répondre hors contexte ;
- pourquoi il peut dire que l'information est introuvable ;
- comment les scores sont utilisés ;
- comment le prompt limite ou non les hallucinations.
"""

import os

from dotenv import load_dotenv

from config import LLM_MODELE, SCORE_MINIMUM, NOMBRE_MAX_SOURCES_LLM

try:
    from .utils_reponse import recuperer_valeur, nettoyer_texte, generer_reponse_introuvable
    from .correcteur_question import CorrecteurQuestion
    from .constructeur_prompt import ConstructeurPrompt
    from .erreurs_groq import GestionnaireErreursGroq
    from .post_traitement_reponse import PostTraitementReponse
except ImportError:
    from utils_reponse import recuperer_valeur, nettoyer_texte, generer_reponse_introuvable
    from correcteur_question import CorrecteurQuestion
    from constructeur_prompt import ConstructeurPrompt
    from erreurs_groq import GestionnaireErreursGroq
    from post_traitement_reponse import PostTraitementReponse


class ReponseLLM:
    """
    Classe responsable de la génération de réponse LLM.

    Elle reçoit :
    - une question utilisateur ;
    - une liste de résultats venant du Service 5.

    Elle produit :
    - une réponse textuelle ;
    - soit générée par Groq ;
    - soit générée localement si Groq n'est pas configuré.

    Le Service 6 utilise cette classe pour :
    - corriger/reformuler la question (délégué à self.correcteur) ;
    - filtrer les résultats ;
    - construire le contexte/le prompt (délégué à self.constructeur) ;
    - appeler le LLM ;
    - détecter les réponses introuvables (délégué à self.post_traitement).
    """

    def __init__(
        self,
        modele=LLM_MODELE,
        # Des extraits denses en chiffres (tableaux budgétaires...) se
        # tokenisent bien plus mal que du texte normal : à 5 extraits de
        # 3500 caractères, on dépasse facilement la limite Groq de 12000
        # tokens/minute (vu en prod : jusqu'à 26601 tokens demandés -> 413,
        # bascule sur la réponse locale brute et illisible).
        longueur_max_segment=1000,
        score_minimum=SCORE_MINIMUM,
        # Volontairement distinct de config.NOMBRE_MAX_RESULTATS (Service 5,
        # =5) : voir le commentaire sur NOMBRE_MAX_SOURCES_LLM dans config.py.
        nombre_max_sources=NOMBRE_MAX_SOURCES_LLM,
    ):
        """
        Initialise le générateur de réponse.

        Plus le score_minimum est bas, plus le chatbot risque d'utiliser
        des segments peu pertinents et donc de répondre hors contexte.

        Plus nombre_max_sources est élevé, plus le contexte envoyé au LLM est long.
        Cela peut aider, mais aussi ajouter du bruit si les résultats ne sont pas pertinents.
        """

        # Charge les variables d'environnement depuis un fichier .env si présent.
        load_dotenv()

        self.modele = modele
        self.longueur_max_segment = longueur_max_segment
        self.score_minimum = score_minimum
        self.nombre_max_sources = nombre_max_sources

        # On récupère la clé Groq depuis le fichier .env ou l'environnement Docker.
        api_key = os.getenv("GROQ_API_KEY")

        # Si aucune clé API Groq n'est disponible,
        # le service fonctionnera en mode local simplifié.
        if api_key is None or api_key.strip() == "":
            self.client = None
        else:
            try:
                # Import de la librairie Groq seulement si une clé API existe.
                from groq import Groq
                # timeout explicite : sans lui, une requête Groq qui ne
                # répond pas (au lieu de renvoyer une erreur rapide) peut
                # rester bloquée indéfiniment, cohérent avec les timeouts
                # déjà utilisés ailleurs dans le projet (gateway -> services
                # internes, 30s).
                self.client = Groq(api_key=api_key, timeout=60.0)
            except ImportError:
                raise ImportError(
                    "La librairie groq n'est pas installée. "
                    "Installe-la avec : pip install groq"
                )

        # Modules dédiés à chacune des responsabilités de la génération de
        # réponse (voir l'en-tête du fichier) : ce fichier n'enchaîne plus
        # que leurs appels, il ne contient plus leur logique en détail.
        self.correcteur = CorrecteurQuestion(self.client, self.modele)
        self.constructeur = ConstructeurPrompt(self.longueur_max_segment)
        self.gestionnaire_erreurs = GestionnaireErreursGroq()
        self.post_traitement = PostTraitementReponse()

    def corriger_question(self, question, historique=None, retourner_analyse=False):
        """
        Corrige/reformule la question utilisateur avant la recherche.
        Si retourner_analyse=False :
        renvoie uniquement la question corrigée, comme avant.
        Si retourner_analyse=True :
        renvoie un dictionnaire contenant :
        - question_corrigee ;
        - question_trop_vague.
        Voir CorrecteurQuestion.corriger pour le détail du fonctionnement.
        """
        return self.correcteur.corriger(question, historique=historique, retourner_analyse=retourner_analyse)

    def reponse_indique_information_introuvable(self, reponse):
        """
        Vérifie si une réponse indique que l'information n'a pas été trouvée.
        Voir PostTraitementReponse.reponse_indique_information_introuvable.
        """
        return self.post_traitement.reponse_indique_information_introuvable(reponse)

    def reponse_est_erreur_groq(self, reponse):
        """
        Vérifie si une réponse est un message d'erreur Groq (limite de débit
        ou question trop complexe) plutôt qu'une vraie réponse.
        Voir GestionnaireErreursGroq.reponse_est_erreur_groq.
        """
        return self.gestionnaire_erreurs.reponse_est_erreur_groq(reponse)

    def filtrer_resultats_utiles(self, resultats):
        """
        Filtre les résultats récupérés depuis le Service 5.

        Un résultat est conservé seulement si :
        - il contient du texte ;
        - son score est supérieur ou égal au score minimum.

        Ensuite :
        - les résultats sont triés par score décroissant, et à score
          strictement égal, par date de publication décroissante (voir
          RechercheDocument.filtrer_resultats_utiles côté Service 5, qui
          applique le même départage pour la même raison) ;
        - on garde seulement les meilleurs résultats selon nombre_max_sources.

        Cette méthode est très importante :
        - si le score minimum est trop bas, le LLM peut recevoir du contexte faible ;
        - si le score minimum est trop haut, le service peut ne rien trouver ;
        - si les mauvais segments passent ce filtre, le LLM peut répondre hors contexte.
        """
        if resultats is None or len(resultats) == 0:
            return []

        resultats_utiles = []

        for resultat in resultats:
            # Récupération et nettoyage du texte du segment.
            texte = recuperer_valeur(resultat, "texte", "")
            texte = nettoyer_texte(texte)

            # Récupération du score de similarité.
            score = recuperer_valeur(resultat, "score", 0)

            try:
                score = float(score)
            except Exception:
                score = 0

            # On garde seulement les segments qui ont du texte
            # et un score suffisant.
            if texte != "" and score >= self.score_minimum:
                resultats_utiles.append(resultat)

        # Tri des résultats du plus pertinent au moins pertinent, et à score
        # égal, du plus récent au plus ancien (date_publication).
        resultats_utiles = sorted(
            resultats_utiles,
            key=lambda resultat: (
                float(resultat.get("score", 0)),
                str(resultat.get("date_publication") or ""),
            ),
            reverse=True
        )

        # On limite le nombre de sources envoyées au LLM.
        return resultats_utiles[:self.nombre_max_sources]

    def generer_reponse_locale(self, filtres=None):
        """
        Génère la réponse de secours utilisée quand Groq n'est pas
        disponible :
        - aucune clé GROQ_API_KEY n'est configurée ;
        - l'appel au LLM échoue ;
        - le LLM renvoie une réponse vide ;
        - aucun résultat utile n'a été trouvé (voir generer_reponse).

        Volontairement limitée à un seul message possible ("information
        introuvable") : sans LLM pour appliquer les règles du prompt
        système (vérification du numéro d'acte exact, règle de récence —
        voir ConstructeurPrompt.construire_instructions_systeme), afficher
        tel quel le premier extrait renvoyé par le Service 5 risquait de
        citer avec confiance un document non vérifié à chaque panne Groq,
        pas seulement en l'absence de résultat. Décision explicite de
        l'utilisateur (2026-07-16) : mieux vaut ne rien affirmer plutôt que
        d'afficher une information non vérifiée par un LLM.

        filtres :
            filtres actifs sur la recherche (numero_jo, type_acte...),
            transmis tel quel à generer_reponse_introuvable pour préciser le
            message : un filtre actif veut dire que l'absence de résultat
            peut venir du filtre (mauvais document sélectionné), pas d'une
            absence réelle dans le corpus.
        """
        return generer_reponse_introuvable(filtres)

    def generer_reponse(self, question, resultats, filtres=None):
        """
        Méthode principale de génération de réponse.

        Entrée :
        - question : question utilisateur ;
        - resultats : résultats de recherche venant du Service 5.
        - filtres : filtres actifs sur cette recherche (numero_jo,
          type_acte...), transmis uniquement pour préciser le message
          "information introuvable" (voir generer_reponse_locale) — ne
          change rien au filtrage des résultats, déjà fait par le Service 5.

        Étapes :
        1. vérifier que la question n'est pas vide ;
        2. filtrer les résultats utiles selon leur score ;
        3. si aucun résultat utile n'existe, répondre "information introuvable" ;
        4. si Groq n'est pas configuré, générer une réponse locale ;
        5. construire les instructions système ;
        6. construire le message utilisateur avec le contexte ;
        7. appeler le LLM ;
        8. nettoyer la réponse ;
        9. en cas d'erreur, revenir à la réponse locale.

        C'est ici que le Service 6 transforme les résultats du RAG
        en réponse finale lisible par l'utilisateur.

        Sortie :
        - un tuple (texte, indice_extrait_cite, portee_generale) ;
        - indice_extrait_cite est le numéro (1-based, dans l'ordre de
          resultats_utiles) de l'extrait que le LLM indique avoir utilisé
          via le marqueur EXTRAIT_UTILISE, ou None si ce marqueur est
          absent (réponse locale, erreur Groq, réponse introuvable...).
          C'est à l'appelant (ServiceReponse.generer) de décider quoi faire
          quand indice_extrait_cite vaut None : par défaut, garder toutes
          les sources utiles plutôt que d'en perdre.
        - portee_generale vaut True si le LLM indique, via le marqueur
          PORTEE, que la question porte sur un acte/document entier,
          False si elle porte sur un point précis, ou None si le marqueur
          est absent (mêmes cas que ci-dessus).
        """
        if question is None or question.strip() == "":
            raise ValueError("La question ne peut pas être vide.")

        # Filtrage des résultats venant du Service 5.
        resultats_utiles = self.filtrer_resultats_utiles(resultats)

        print("\n===== DEBUG SERVICE 6 =====", flush=True)
        print(f"Question            : {question}", flush=True)
        print(f"Résultats reçus     : {len(resultats or [])}", flush=True)
        print(f"Résultats utiles    : {len(resultats_utiles)}", flush=True)
        print(f"Score minimum       : {self.score_minimum}", flush=True)

        for i, resultat in enumerate(resultats_utiles, start=1):
            print("\n----------------------------------------", flush=True)
            print(f"Résultat {i}", flush=True)
            print(f"  score       : {resultat.get('score')}", flush=True)
            print(f"  titre       : {resultat.get('titre_document')}", flush=True)
            print(f"  chunk_id    : {resultat.get('chunk_id')}", flush=True)

        print("=========================================\n", flush=True)

        # Si aucun segment n'est assez pertinent,
        # on considère que l'information n'a pas été trouvée. Délégué à
        # generer_reponse_locale (qui gère déjà ce cas vide) plutôt
        # qu'appelé directement ici, pour que le message tienne compte des
        # filtres actifs à un seul endroit.
        if len(resultats_utiles) == 0:
            return self.generer_reponse_locale(filtres=filtres), None, None

        # Si aucune clé Groq n'est configurée, on utilise la réponse locale.
        if self.client is None:
            return self.generer_reponse_locale(filtres=filtres), None, None

        # Construction du prompt :
        # - instructions système ;
        # - message utilisateur avec question + contexte.
        instructions = self.constructeur.construire_instructions_systeme()
        message = self.constructeur.construire_message_utilisateur(question, resultats_utiles)
        print("\n===== PROMPT ENVOYÉ À GROQ =====", flush=True)
        print(message, flush=True)
        print("================================\n", flush=True)

        try:
            reponse_brute = self.client.chat.completions.with_raw_response.create(
                model=self.modele,
                messages=[
                    {"role": "system", "content": instructions},
                    {"role": "user", "content": message}
                ],
                temperature=0.3,
                max_tokens=1024
            )

            completion = reponse_brute.parse()
            self.gestionnaire_erreurs.afficher_cout_et_solde_tokens(completion, reponse_brute.headers)

            reponse_texte = completion.choices[0].message.content
            print("\n===== RÉPONSE BRUTE GROQ =====", flush=True)
            print(reponse_texte, flush=True)
            print("==============================\n", flush=True)

            # Si le LLM renvoie une réponse vide,
            # on revient à une réponse locale.
            if reponse_texte is None or reponse_texte.strip() == "":
                return self.generer_reponse_locale(filtres=filtres), None, None

            # On identifie l'extrait cité et la portée AVANT nettoyage (ces
            # marqueurs sont retirés du texte affiché par nettoyer_reponse_llm).
            indice_extrait_cite = self.post_traitement.extraire_numero_extrait_cite(reponse_texte)
            portee_generale = self.post_traitement.extraire_portee_generale(reponse_texte)

            # Nettoyage final de la réponse LLM.
            return self.post_traitement.nettoyer_reponse_llm(reponse_texte, filtres=filtres), indice_extrait_cite, portee_generale

        except Exception as erreur:
            # Si Groq échoue, on ne bloque pas le service.
            # On affiche l'erreur et on génère une réponse locale.
            print("\n===== ERREUR APPEL GROQ =====", flush=True)
            print(f"  erreur : {erreur}", flush=True)

            if self.gestionnaire_erreurs.erreur_est_limite_taux(erreur):
                if self.gestionnaire_erreurs.erreur_est_trop_complexe(erreur):
                    print("  cause  : question trop complexe (contexte trop volumineux)", flush=True)
                    print("==============================\n", flush=True)
                    return self.gestionnaire_erreurs.generer_reponse_trop_complexe(), None, None

                delai = self.gestionnaire_erreurs.extraire_delai_attente(erreur)
                print(f"  cause  : limite de débit Groq atteinte, délai indiqué = {delai}", flush=True)
                print("==============================\n", flush=True)
                return self.gestionnaire_erreurs.generer_reponse_limite_atteinte(delai), None, None

            print("  action : réponse locale utilisée à la place", flush=True)
            print("==============================\n", flush=True)

            return self.generer_reponse_locale(filtres=filtres), None, None
