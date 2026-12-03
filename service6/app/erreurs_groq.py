"""
Service 6 - erreurs_groq.py

Détecte et met en forme les erreurs renvoyées par l'API Groq (limite de
débit, question trop volumineuse pour le quota) en réponses lisibles pour
l'utilisateur.

Extrait de reponse_llm.py pour séparer cette responsabilité (comprendre
pourquoi l'appel Groq a échoué) du reste de la génération de réponse.
"""

import re


class GestionnaireErreursGroq:
    """
    Regroupe la détection et la mise en forme des erreurs Groq liées aux
    limites de débit/quota (les seules que reponse_llm.py traite
    spécifiquement ; les autres erreurs retombent sur la réponse locale).
    """

    def erreur_est_limite_taux(self, erreur):
        """
        Détecte si l'échec de l'appel Groq vient d'une limite de débit
        dépassée (quota de tokens/minute, HTTP 429/413), plutôt que d'une
        autre panne (clé invalide, réseau, modèle inconnu...).
        """
        texte_erreur = str(erreur).lower()
        marqueurs = ["rate_limit_exceeded", "tokens per minute", "429", "413"]
        return any(marqueur in texte_erreur for marqueur in marqueurs)

    def extraire_limite_et_demande(self, erreur):
        """
        Extrait les valeurs "Limit" et "Requested" du message d'erreur Groq
        (ex : "... TPM: Limit 12000, Requested 15412 ...").
        Renvoie (None, None) si le format ne correspond pas.
        """
        correspondance = re.search(
            r"Limit\s+(\d+).*?Requested\s+(\d+)",
            str(erreur),
            re.IGNORECASE,
        )
        if not correspondance:
            return None, None
        return int(correspondance.group(1)), int(correspondance.group(2))

    def erreur_est_trop_complexe(self, erreur):
        """
        Différencie deux causes d'échec "limite de débit" :
        - la question demande à elle seule un contexte trop volumineux
          (Requested très supérieur à Limit : même une fenêtre de quota
          totalement vide n'aurait pas suffi) -> question "trop complexe" ;
        - sinon, c'est un cumul de requêtes récentes qui a épuisé le quota
          (Requested juste au-dessus de Limit) -> vraie limite de débit,
          transitoire, qui se résorbe en réessayant un peu plus tard.
        """
        limite, demande = self.extraire_limite_et_demande(erreur)
        if limite is None or demande is None:
            return False
        return demande > limite * 1

    def generer_reponse_trop_complexe(self):
        return (
            "Réponse :\n"
            "Cette question demande d'analyser un contenu trop volumineux pour "
            "l'assistant IA. Essaie de reformuler ta question de façon plus "
            "précise ou plus courte."
        )

    def extraire_delai_attente(self, erreur):
        """
        Extrait le délai indiqué par Groq dans le message d'erreur
        (ex : "Please try again in 32m54.239999999s" ou "in 220ms").
        Renvoie une chaîne lisible (ex : "32m54s") ou None si absente.

        Utile car ce délai varie énormément selon le quota concerné :
        quelques secondes pour la limite par minute (TPM), potentiellement
        des dizaines de minutes pour la limite quotidienne (TPD).
        """
        correspondance = re.search(
            r"try again in\s+((?:\d+h)?\s*(?:\d+m)?\s*[\d.]+m?s)",
            str(erreur),
            re.IGNORECASE,
        )
        if not correspondance:
            return None

        # Les secondes arrivent avec plein de décimales (54.239999999s) :
        # on les arrondit pour un affichage plus lisible.
        return re.sub(r"(\d+)\.\d+s", r"\1s", correspondance.group(1))

    def generer_reponse_limite_atteinte(self, delai=None):
        if delai:
            phrase_delai = f"Merci de réessayer dans {delai}."
        else:
            phrase_delai = "Merci de réessayer dans quelques instants."

        return (
            "Réponse :\n"
            "La limite de requêtes de l'assistant IA a été atteinte "
            "(trop de questions posées en peu de temps). "
            + phrase_delai
        )

    def reponse_est_erreur_groq(self, reponse):
        """
        Vérifie si le texte est un des deux messages d'erreur générés par
        cette classe (limite de débit ou question trop complexe), plutôt
        qu'une vraie réponse issue des extraits.

        Utile côté ServiceReponse.generer : dans ces deux cas, Groq n'a
        jamais eu la main sur les extraits envoyés (l'appel a échoué avant
        ou pendant), donc rien ne garantit que les sources renvoyées par le
        Service 5 répondent à la question — elles ne doivent pas être
        affichées comme si elles avaient fondé une réponse.
        """
        if reponse is None:
            return False

        return (
            "limite de requêtes de l'assistant ia a été atteinte" in reponse.lower()
            or "trop volumineux pour l'assistant ia" in reponse.lower()
        )

    def afficher_cout_et_solde_tokens(self, completion, entetes):
        """
        Affiche dans les logs le coût en tokens de l'appel Groq qui vient de
        réussir, ainsi que le solde restant sur le quota tokens/minute (TPM),
        lu directement dans les en-têtes de réponse de Groq.
        """
        cout = None
        if getattr(completion, "usage", None) is not None:
            cout = completion.usage.total_tokens

        restant = entetes.get("x-ratelimit-remaining-tokens")
        limite = entetes.get("x-ratelimit-limit-tokens")
        reinitialisation = entetes.get("x-ratelimit-reset-tokens")

        print(
            f"Groq — coût de la question : {cout} tokens | "
            f"solde restant : {restant}/{limite} tokens "
            f"(réinitialisation dans {reinitialisation})"
        )
