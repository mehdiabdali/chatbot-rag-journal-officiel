"""
Service 6 - utils_reponse.py

Petites fonctions utilitaires partagées par plusieurs modules de génération
de réponse (constructeur_prompt, post_traitement_reponse, reponse_llm...).

Aucune ne dépend d'un état d'instance : ce sont des fonctions pures, pas des
méthodes, pour éviter que des classes différentes se dépendent inutilement
les unes des autres juste pour réutiliser ce petit bout de logique commun.
"""

import re


def recuperer_valeur(resultat, cle, valeur_defaut=None):
    """
    Récupère une valeur dans un résultat de recherche.

    Cette fonction évite les erreurs si :
    - le résultat vaut None ;
    - la clé n'existe pas ;
    - une métadonnée est manquante.
    """
    if resultat is None:
        return valeur_defaut
    return resultat.get(cle, valeur_defaut)


def nettoyer_texte(texte):
    """
    Nettoie un texte avant de l'utiliser.

    Nettoyage effectué :
    - remplace les retours à la ligne par des espaces ;
    - réduit les espaces multiples ;
    - supprime les espaces au début et à la fin.

    Cela permet d'envoyer au LLM un contexte plus propre.
    """
    if texte is None:
        return ""

    texte = str(texte)
    texte = texte.replace("\n", " ")
    texte = re.sub(r"\s+", " ", texte)

    return texte.strip()


def formater_pages(page_debut, page_fin):
    """
    Formate les pages d'un segment pour les sources.

    Cas possibles :
    - aucune page connue : "Non disponible" ;
    - une seule page : "3" ;
    - intervalle de pages : "3 à 5".
    """
    if page_debut is None and page_fin is None:
        return "Non disponible"

    if page_fin is None or page_debut == page_fin:
        return str(page_debut)

    return str(page_debut) + " à " + str(page_fin)


def generer_reponse_introuvable(filtres=None):
    """
    Génère une réponse standard quand l'information n'est pas trouvée.

    Cette réponse est utilisée quand :
    - aucun résultat utile n'est disponible ;
    - les scores sont trop faibles ;
    - le LLM dit lui-même que l'information n'est pas présente ;
    - la question est hors contexte documentaire.

    filtres :
        filtres actifs sur la recherche (numero_jo, type_acte...), ou None/
        vide si la recherche portait sur tout le corpus. Quand un filtre est
        actif, "les documents disponibles" est trompeur : l'absence de
        résultat peut simplement venir du filtre qui a exclu le bon
        document, pas d'une absence réelle dans le corpus. Le message
        précise alors qu'on a cherché dans ce document précis — en
        rappelant le numéro de JO filtré s'il est disponible, pour que
        l'utilisateur sache immédiatement quel filtre est en cause.

    Important :
    Cette réponse contient aussi "Aucune source utilisée."
    """
    if filtres:
        numero_jo = filtres.get("numero_jo") if isinstance(filtres, dict) else None
        if numero_jo:
            return (
                "Réponse :\n"
                "L'information n'a pas été trouvée dans ce document "
                "(Journal Officiel n° " + str(numero_jo) + ")."
            )

        return (
            "Réponse :\n"
            "L'information n'a pas été trouvée dans ce document."
        )

    return (
        "Réponse :\n"
        "L'information n'a pas été trouvée dans les documents disponibles."
    )
