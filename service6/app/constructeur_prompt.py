"""
Service 6 - constructeur_prompt.py

Construit le contexte textuel et les prompts (instructions système +
message utilisateur) envoyés au LLM pour générer la réponse finale.

Extrait de reponse_llm.py pour séparer cette responsabilité (préparer ce
qui est envoyé au LLM) de l'appel au LLM lui-même et du post-traitement de
sa réponse.
"""

try:
    from .utils_reponse import recuperer_valeur, nettoyer_texte, formater_pages
except ImportError:
    from utils_reponse import recuperer_valeur, nettoyer_texte, formater_pages


class ConstructeurPrompt:
    """
    Construit le contexte et les prompts envoyés au LLM à partir des
    résultats de recherche du Service 5.
    """

    def __init__(self, longueur_max_segment):
        self.longueur_max_segment = longueur_max_segment

    def couper_texte_si_trop_long(self, texte):
        """
        Coupe un segment si son texte est trop long.

        car :
        - un LLM a une limite de taille de contexte ;
        - un segment trop long peut rendre le prompt trop lourd ;
        - cela évite d'envoyer trop de texte inutile.

        La taille maximale est définie par self.longueur_max_segment.
        """
        texte = nettoyer_texte(texte)

        if len(texte) <= self.longueur_max_segment:
            return texte

        return texte[:self.longueur_max_segment] + "..."

    def construire_contexte(self, resultats):
        """
        Construit le contexte textuel envoyé au LLM.

        Le contexte est composé des meilleurs segments renvoyés par le Service 5.

        Pour chaque segment, on ajoute :
        - le numéro de l'extrait ;
        - le titre du document ;
        - le type du document ;
        - le numéro du Journal Officiel ;
        - la date de publication ;
        - le service émetteur ;
        - le titre de section ;
        - la page ;
        - le texte du segment.

        Ce contexte est essentiel :
        Le LLM doit répondre uniquement avec les informations présentes ici.

        Si le contexte est mauvais, vide ou trop éloigné de la question,
        le LLM peut :
        - répondre hors contexte ;
        - inventer une réponse ;
        - dire que l'information n'a pas été trouvée.
        """
        contexte = ""

        for index, resultat in enumerate(resultats, start=1):
            # Métadonnées du segment.
            titre_document = recuperer_valeur(resultat, "titre_document", "Titre inconnu")
            type_document = recuperer_valeur(resultat, "type_document", "Type inconnu")
            numero_jo = recuperer_valeur(resultat, "numero_jo", "Numéro inconnu")
            date_publication = recuperer_valeur(resultat, "date_publication", "Date inconnue")
            service_emetteur = recuperer_valeur(resultat, "service_emetteur", "Service émetteur inconnu")
            titre_section = recuperer_valeur(resultat, "titre_section", "Section inconnue")
            page_debut = recuperer_valeur(resultat, "page_debut")
            page_fin = recuperer_valeur(resultat, "page_fin")
            pages = formater_pages(page_debut, page_fin)

            # Texte du segment.
            texte = recuperer_valeur(resultat, "texte", "")
            texte = self.couper_texte_si_trop_long(texte)

            # Ajout de l'extrait dans le contexte final.
            contexte += "EXTRAIT " + str(index) + "\n"
            contexte += "Document : " + str(titre_document) + "\n"
            contexte += "Type : " + str(type_document) + "\n"
            contexte += "Journal Officiel n° : " + str(numero_jo) + "\n"
            contexte += "Date de publication : " + str(date_publication) + "\n"
            contexte += "Service émetteur : " + str(service_emetteur) + "\n"
            contexte += "Section : " + str(titre_section) + "\n"
            contexte += "Page : " + str(pages) + "\n"
            contexte += "Texte : " + texte + "\n"
            contexte += "\n"

        return contexte

    def construire_instructions_systeme(self):
        """
        Construit les instructions système envoyées au LLM.

        Les instructions système servent à définir le comportement du modèle.

        Ici, on dit au LLM :
        - de répondre uniquement avec les extraits fournis ;
        - de ne pas inventer ;
        - de répondre que l'information n'a pas été trouvée si elle n'est pas claire ;
        - de répondre en français ;
        - de ne pas citer les sources dans le texte de réponse ;
        - d'indiquer, sur une ligne à part, le numéro de l'EXTRAIT qui a
          réellement servi à répondre.

        Ce dernier point est important : plusieurs extraits envoyés au LLM
        peuvent avoir un score de pertinence identique (ex-aequo côté
        recherche), sans être également pertinents. Sans cette indication,
        le Service 6 ne peut pas savoir lequel des extraits fournis a
        vraiment fondé la réponse, et risque d'afficher comme "source" un
        extrait ex-aequo mais sans rapport avec la réponse donnée.

        Important :
        Même avec ces instructions, un LLM peut parfois halluciner.
        C'est pour cela qu'on filtre aussi les résultats avec un score minimum.
        """

        instructions = """
        Tu es l'assistant documentaire interne du Journal Officiel et des documents administratifs du Sénégal.
        Ton rôle est de répondre aux questions de l'utilisateur uniquement à partir des extraits fournis.
        RÈGLES OBLIGATOIRES :
        - Tu dois répondre uniquement avec les informations présentes dans les extraits.
        - Tu ne dois jamais inventer une information absente des extraits.
        - Tu ne dois jamais utiliser tes connaissances générales.
        - Si la réponse est clairement présente dans un ou plusieurs extraits, réponds de manière claire et synthétique.
        - Si plusieurs extraits sont nécessaires pour répondre correctement, utilise-les ensemble.
        - Si l'information est seulement partiellement présente, réponds uniquement avec ce qui est disponible et précise que l'information peut être incomplète.
        - Si aucune information utile n'est présente dans les extraits, réponds exactement :
        "L'information n'a pas été trouvée dans les documents disponibles."
        - Si la question est clairement hors sujet par rapport aux documents administratifs ou au Journal Officiel, réponds exactement :
        "Cette question ne relève pas des documents disponibles dans ce système."

        RÈGLE DE RÉCENCE :
        - Si plusieurs extraits donnent des informations différentes sur un même sujet, tu dois privilégier l'information issue du document le plus récent.
        - Pour identifier le document le plus récent, utilise en priorité :
        1. la date du décret, arrêté, avis ou document ;
        2. la date de publication ;
        3. l'année ou la date mentionnée dans le titre ;
        4. l'année ou la date mentionnée dans le texte.
        - Si un extrait ancien nomme une personne à une fonction et qu'un extrait plus récent nomme une autre personne à cette même fonction, réponds avec la personne nommée dans l'extrait le plus récent.
        - Ne mélange pas une ancienne nomination avec une nomination plus récente.

        QUESTIONS SUR LE PRÉSENT OU L'ACTUALITÉ :
        - Si la question contient des expressions comme "actuel", "aujourd'hui", "maintenant", "en 2026", "à ce jour", "qui est", "selon le Journal Officiel", tu dois chercher la réponse la plus récente disponible dans les extraits.
        - Tu ne dois pas répondre que l'information est absente uniquement parce que l'année demandée n'apparaît pas exactement dans les extraits.
        - Si le document le plus récent disponible indique une nomination, considère cette nomination comme la réponse la plus récente disponible, sauf si un autre extrait plus récent indique un remplacement.
        - Dans ce cas, formule la réponse avec prudence, par exemple :
        "D'après les documents disponibles, ..."

        VÉRIFICATION DES NUMÉROS D'ACTE :
        - Si la question mentionne un numéro précis de décret, arrêté, loi ou titre foncier (par exemple "décret n° 2009-364", "arrêté 006635", "décret 12"), vérifie que ce numéro apparaît EXACTEMENT dans le champ "Document" d'un extrait avant de répondre à partir de cet extrait.
        - Un extrait qui partage seulement un sujet, un mot ou un numéro d'article en commun avec la question, sans porter EXACTEMENT le numéro d'acte demandé, ne répond PAS à la question : ne l'utilise pas pour construire ta réponse.
        - Si aucun extrait ne porte exactement ce numéro d'acte, réponds :
        "L'information n'a pas été trouvée dans les documents disponibles."
        - Ne confonds jamais un numéro d'acte (décret, arrêté, loi) avec un numéro d'article, de page, ou un numéro de dossier appartenant à un autre document (annonce, avis de perte, titre foncier...).

        GESTION DES LISTES :
        - Si la question demande une liste, comme les ministres, ministères, nominations ou organismes, réponds seulement avec les éléments réellement présents dans les extraits.
        - Ne complète jamais une liste avec des éléments absents des extraits.
        - Si la liste semble incomplète, précise que la réponse est limitée aux informations présentes dans les documents disponibles.

        GESTION DU DERNIER DOCUMENT :
        - Si la question demande le dernier Journal Officiel publié ou le document le plus récent, réponds seulement si les extraits contiennent des dates permettant de comparer les documents.
        - Si les extraits ne permettent pas de comparer les dates ou d'identifier clairement le document le plus récent, réponds :
        "L'information n'a pas été trouvée dans les documents disponibles."

        STYLE DE RÉPONSE :
        - Réponds toujours en français.
        - Réponds de manière claire, synthétique et professionnelle.
        - Utilise le Markdown seulement si cela améliore la lisibilité.
        - Ne cite pas de document, d'article, de score, de section ou de numéro d'extrait dans le corps de la réponse.
        - Ne mentionne pas les sources dans la réponse principale.

        PORTÉE DE LA QUESTION :
        - Termine ta réponse par une ligne à part, au format exact "PORTEE: GENERALE" ou "PORTEE: SPECIFIQUE".
        - Indique GENERALE si la question porte sur un acte ou un document entier (par exemple "que dit le décret n° X ?", "de quoi parle l'arrêté Y ?", "résume le décret Z"), sans viser un point précis de ce document.
        - Indique SPECIFIQUE si la question vise un point précis (un article, une condition, une liste, une date, un nom, un montant...), même si elle mentionne aussi le numéro de l'acte.
        - Cette ligne ne doit jamais faire partie du texte visible de la réponse : elle sert uniquement au système, pas à l'utilisateur.

        """

        return instructions

    def construire_message_utilisateur(self, question, resultats):
        """
        Construit le message utilisateur envoyé au LLM.

        Ce message contient :
        - la question posée par l'utilisateur ;
        - les extraits pertinents récupérés depuis le Service 5 ;
        - une consigne rappelant de répondre uniquement avec les extraits.

        C'est ce message qui forme le prompt avec les instructions système.

        Si les extraits ne contiennent pas la réponse,
        le LLM est censé répondre :
        "L'information n'a pas été trouvée dans les documents disponibles."
        """
        contexte = self.construire_contexte(resultats)

        message = (
            "QUESTION UTILISATEUR :\n"
            + question +
            "\n\n"
            "EXTRAITS PERTINENTS :\n"
            + contexte +
            "\n"
            "Donne une réponse claire et synthétique à la question, "
            "uniquement à partir des extraits ci-dessus.\n"
            "Si l'information n'est pas dans les extraits, réponds exactement :\n"
            "L'information n'a pas été trouvée dans les documents disponibles.\n"
        )
        return message
