"""
Service 6 - post_traitement_reponse.py

Analyse et nettoie le texte renvoyé par le LLM une fois la réponse générée :
détecte les réponses "information introuvable", extrait/retire le marqueur
EXTRAIT_UTILISE, etc.

Extrait de reponse_llm.py pour séparer cette responsabilité (que faire du
texte une fois qu'on l'a) de sa génération (le prompt, l'appel Groq).
"""

import re

try:
    from .utils_reponse import nettoyer_texte, generer_reponse_introuvable
except ImportError:
    from utils_reponse import nettoyer_texte, generer_reponse_introuvable


class PostTraitementReponse:
    """
    Regroupe l'analyse et le nettoyage du texte brut renvoyé par le LLM.
    """

    def reponse_indique_information_introuvable(self, reponse):
        """
        Vérifie si une réponse indique que l'information n'a pas été trouvée.

        Vérifie la présence des phrases COMPLÈTES que le prompt système
        (ConstructeurPrompt.construire_instructions_systeme) instruit le LLM
        de produire mot pour mot dans ce cas, plus les variantes générées
        par le fallback local (utils_reponse.generer_reponse_introuvable) —
        pas de fragments courts ("aucune information", "je ne trouve pas...")
        qui peuvent apparaître par coïncidence dans un extrait de texte
        juridique légitimement cité (ex. "Aucune information complémentaire
        n'est requise"), ce qui effaçait alors à tort une bonne réponse et
        ses sources (voir audit backend 2026-07-16).

        Elle est utilisée pour décider si les sources doivent être masquées
        dans la réponse finale.

        Limite :
        Cette vérification dépend du texte généré. Si le LLM reformule
        légèrement une de ces phrases plutôt que de la reproduire mot pour
        mot (malgré l'instruction du prompt), cette méthode peut ne pas la
        détecter — préféré au risque inverse (faux positif sur du texte
        cité légitime).
        """
        if reponse is None:
            return True

        texte = nettoyer_texte(reponse).lower()

        expressions_introuvable = [
            # LLM (voir "RÈGLES OBLIGATOIRES" du prompt système) + variante
            # par défaut du fallback local (generer_reponse_introuvable).
            "l'information n'a pas été trouvée dans les documents disponibles",
            "l’information n’a pas été trouvée dans les documents disponibles",
            # Variantes du fallback local quand un filtre (numero_jo) est actif.
            "l'information n'a pas été trouvée dans ce document",
            "l’information n’a pas été trouvée dans ce document",
            # LLM, cas "question hors sujet" (même règle du prompt système).
            "cette question ne relève pas des documents disponibles dans ce système",
        ]

        for expression in expressions_introuvable:
            if expression in texte:
                return True

        return False

    def extraire_numero_extrait_cite(self, reponse):
        """
        Extrait le numéro d'EXTRAIT indiqué par le LLM via le marqueur
        "EXTRAIT_UTILISE: <numéro>" (voir ConstructeurPrompt.construire_instructions_systeme).

        Renvoie un entier (numéro 1-based, dans l'ordre des extraits envoyés
        au LLM) ou None si le marqueur est absent ou mal formé.

        Ce numéro sert à identifier, parmi plusieurs extraits ex-aequo en
        score, celui qui a réellement fondé la réponse — voir
        ServiceReponse.generer dans service.py.
        """
        if reponse is None:
            return None

        correspondance = re.search(
            r"EXTRAIT_UTILISE\s*:\s*(\d+)",
            reponse,
            re.IGNORECASE,
        )
        if not correspondance:
            return None

        try:
            return int(correspondance.group(1))
        except ValueError:
            return None

    def retirer_marqueur_extrait(self, reponse):
        """
        Retire la ligne "EXTRAIT_UTILISE: <numéro>" du texte final, pour
        qu'elle ne soit jamais visible par l'utilisateur.
        """
        if reponse is None:
            return reponse

        return re.sub(
            r"\n?\s*EXTRAIT_UTILISE\s*:\s*\d+\s*\.?\s*",
            "",
            reponse,
            flags=re.IGNORECASE,
        ).strip()

    def extraire_portee_generale(self, reponse):
        """
        Extrait la portée indiquée par le LLM via le marqueur
        "PORTEE: GENERALE" ou "PORTEE: SPECIFIQUE" (voir
        ConstructeurPrompt.construire_instructions_systeme).

        Renvoie True si la question porte sur un acte/document entier,
        False si elle porte sur un point précis, ou None si le marqueur
        est absent ou mal formé (réponse locale, erreur Groq...).

        Sert à décider, côté gateway, si le lecteur PDF doit sauter
        directement à l'extrait cité ou s'ouvrir simplement à la première
        page du document (voir Backend/gateway/main.py).
        """
        if reponse is None:
            return None

        correspondance = re.search(
            r"PORTEE\s*:\s*(GENERALE|SPECIFIQUE)",
            reponse,
            re.IGNORECASE,
        )
        if not correspondance:
            return None

        return correspondance.group(1).upper() == "GENERALE"

    def retirer_marqueur_portee(self, reponse):
        """
        Retire la ligne "PORTEE: <GENERALE|SPECIFIQUE>" du texte final,
        pour qu'elle ne soit jamais visible par l'utilisateur.
        """
        if reponse is None:
            return reponse

        return re.sub(
            r"\n?\s*PORTEE\s*:\s*(GENERALE|SPECIFIQUE)\s*\.?\s*",
            "",
            reponse,
            flags=re.IGNORECASE,
        ).strip()

    def nettoyer_reponse_llm(self, reponse, filtres=None):
        """
        Nettoie la réponse générée par le LLM.

        Si la réponse indique que l'information est introuvable,
        on remplace la réponse par le format standard du service.

        filtres :
            filtres actifs sur la recherche (numero_jo, type_acte...),
            transmis à generer_reponse_introuvable pour préciser le message
            de remplacement quand un filtre est actif (voir utils_reponse.py).

        Sinon, on retire les marqueurs EXTRAIT_UTILISE et PORTEE (qui ne
        doivent jamais être affichés) et on renvoie le texte sans espaces
        inutiles.
        """
        if self.reponse_indique_information_introuvable(reponse):
            return generer_reponse_introuvable(filtres)

        return self.retirer_marqueur_portee(self.retirer_marqueur_extrait(reponse))
