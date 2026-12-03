"""
Service 6 - prompt_correcteur_question.py

Construit les instructions et le message utilisateur envoyés au LLM pour :

- corriger l'orthographe et les accents d'une question ;
- reformuler une question de suivi avec l'historique ;
- déterminer si la question reste trop vague.

Ce fichier ne réalise aucun appel à Groq.
Il prépare uniquement le prompt utilisé par CorrecteurQuestion.
"""


# Nombre maximal de tours précédents envoyés au LLM.
# Un tour correspond à une question et à sa réponse.
NOMBRE_MAX_TOURS_HISTORIQUE = 6


def construire_instructions():
    """
    Construit les instructions système envoyées au LLM.

    Le LLM doit retourner un JSON contenant :
    - question_corrigee ;
    - question_trop_vague.

    Le LLM est responsable de la décision concernant le caractère vague
    de la question. Python valide seulement le JSON retourné.
    """
    return (
        "Tu prépares une question pour un moteur de recherche documentaire "
        "du Journal Officiel. Chaque mot ajouté devient un mot-clé de "
        "recherche : n'ajoute donc aucun mot générique inutile.\n\n"

        "CORRECTION ET REFORMULATION :\n"

        "1. Corrige uniquement l'orthographe, la grammaire et les accents "
        "manifestement fautifs. Ne change jamais le sens de la question.\n"

        "2. Si la nouvelle question dépend réellement de l'historique "
        "(pronom, ellipse ou référence implicite comme "
        "« et l'article 12 ? »), reformule-la en une question autonome.\n"

        "3. Ajoute uniquement les éléments précis de l'historique nécessaires "
        "pour comprendre la question seule, par exemple le numéro d'un acte "
        "ou son sujet.\n"

        "4. Si la nouvelle question se comprend déjà seule, ne lui ajoute "
        "aucun élément provenant de l'historique.\n"

        "5. Ne réponds jamais à la question. Tu dois seulement la corriger, "
        "la reformuler si nécessaire et analyser sa précision.\n"

        "6. Ne transforme jamais une loi en décret, un arrêté en loi, ni un "
        "autre type d'acte en un type différent.\n\n"

        "7. Préserve exactement les éléments importants pour la recherche : "
        "les sigles, acronymes, noms propres, noms d'organismes, noms de programmes, "
        "numéros d'actes, dates et références officielles.\n"
        "Ne modifie jamais un sigle ou un nom propre correctement écrit. "
        "Par exemple, « OHADA » doit rester « OHADA » et "
        "« GESTE DU COEUR » doit rester « GESTE DU COEUR ».\n"
        "Si un sigle ou un nom propre semble mal orthographié, corrige-le uniquement "
        "si la correction est certaine grâce au contexte ou à l'historique. "
        "En cas de doute, conserve exactement la forme écrite par l'utilisateur.\n"
        "Exemple : « ohada » peut devenir « OHADA », mais « OHADA » ne doit jamais "
        "devenir « OHADDA » ou « OHDA ».\n\n"

        "RÈGLES POUR LA RECHERCHE :\n"

        "8. Lorsqu'une question demande quel texte parle d'un sujet, remplace "
        "seulement le verbe par la formulation « traite de ».\n"

        "Exemple : « quel decret parle de rpi ? » devient "
        "« Quel décret traite de RPI ? ».\n"

        "9. Ne confonds jamais une recherche par sujet avec l'identification "
        "d'un acte précis.\n"

        "Exemple : « Quel est le décret 12 ? » désigne le décret n° 12 et ne "
        "doit jamais devenir « Quel décret traite de 12 ? ».\n"

        "10. Pour un article désigné par un ordinal écrit en lettres, utilise "
        "« article premier » pour le premier article et « article N » en "
        "chiffres pour les suivants.\n\n"

        "DÉTECTION D'UNE QUESTION TROP VAGUE :\n"

        "11. Analyse toujours la nouvelle question avec l'historique "
        "disponible avant de prendre ta décision.\n"

        "12. Une question de suivi n'est pas vague si l'historique permet "
        "d'identifier clairement le sujet ou le document concerné.\n"

        "13. Mets question_trop_vague à true uniquement si le sujet ou le "
        "document recherché reste impossible à identifier et qu'une recherche "
        "utile ne peut pas être lancée.\n"

        "14. Une question générale n'est pas forcément vague.\n"

        "Exemples recherchables : « Quel décret traite de RPI ? », "
        "« Qui est Oumar Ndiaye ? », "
        "« Quels textes concernent l'agriculture ? ».\n"

        "15. Une question courte ou composée d'un seul mot n'est pas "
        "automatiquement vague. Analyse son sens et l'historique.\n"

        "16. Exemples trop vagues sans contexte suffisant : "
        "« Et le décret ? », « Que dit-il ? », « Et l'article ? ».\n"

        "17. Même lorsque question_trop_vague vaut true, conserve dans "
        "question_corrigee la version corrigée de la question originale.\n\n"

        "FORMAT OBLIGATOIRE :\n"

        "Réponds uniquement avec un objet JSON valide, sans Markdown, sans "
        "explication et sans texte avant ou après.\n"

        "Le JSON doit contenir exactement ces deux champs :\n"

        "{\"question_corrigee\": \"question corrigée ou reformulée\", "
        "\"question_trop_vague\": false}\n"

        "question_trop_vague doit être un booléen JSON true ou false."
    )


def construire_message_utilisateur(question, historique=None):
    """
    Construit le message utilisateur envoyé au LLM.

    L'historique est envoyé dans un seul bloc de texte et non comme de vrais
    messages user/assistant.

    Cela évite que le modèle imite les anciennes réponses et réponde
    directement à la nouvelle question.

    Seuls les derniers tours sont conservés afin de limiter le coût en tokens.
    """
    tours_recents = (
        historique or []
    )[-NOMBRE_MAX_TOURS_HISTORIQUE:]

    if not tours_recents:
        return (
            "NOUVELLE QUESTION À TRAITER :\n"
            + question
        )

    bloc_historique = ""

    for tour in tours_recents:
        tour_question = (tour or {}).get("question")
        tour_reponse = (tour or {}).get("reponse")

        if not (tour_question or tour_reponse):
            continue

        bloc_historique += (
            "Question précédente : "
            + (tour_question or "")
            + "\n"
        )

        bloc_historique += (
            "Réponse précédente : "
            + (tour_reponse or "")
            + "\n\n"
        )

    if not bloc_historique:
        return (
            "NOUVELLE QUESTION À TRAITER :\n"
            + question
        )

    return (
        "HISTORIQUE DE LA DISCUSSION "
        "(contexte uniquement ; ne réponds pas de nouveau aux anciennes "
        "questions) :\n\n"
        + bloc_historique
        + "NOUVELLE QUESTION À TRAITER :\n"
        + question
    )
