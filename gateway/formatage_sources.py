"""
Fonctions de prÃ©paration des sources affichÃ©es par le frontend.
"""


def extraire_ancre_recherche(texte, nombre_mots=8):
    """
    Construit un court extrait littÃ©ral utilisÃ© comme ancre dans le lecteur PDF.

    Une ancre courte rÃ©siste mieux aux diffÃ©rences de mise en page et aux
    petites erreurs d'OCR qu'une phrase complÃ¨te.
    """
    if not texte:
        return ""

    mots = str(texte).split()

    return " ".join(
        mots[:nombre_mots]
    )


def construire_source(resultat, portee_generale=None):
    """
    Convertit une source du Service 6 au format attendu par le frontend.

    Pour une question portant sur un document entier, aucune ancre de texte
    n'est ajoutÃ©e : le PDF doit s'ouvrir au dÃ©but. Pour une question prÃ©cise,
    un extrait court permet au lecteur de retrouver le passage concernÃ©.
    """
    resultat = resultat or {}

    identifiant = (
        resultat.get("chemin_minio")
        or resultat.get("document_id")
        or resultat.get("titre_document")
        or ""
    )

    extrait = ""
    if portee_generale is not True:
        extrait = extraire_ancre_recherche(
            resultat.get("texte", "")
        )

    page = resultat.get("page_debut") or 1

    try:
        page = int(page)
    except (TypeError, ValueError):
        page = 1

    return {
        "id_document": str(identifiant),
        "titre_document": resultat.get(
            "titre_document",
            "Document inconnu",
        ),
        "type_acte": resultat.get("type_acte"),
        "numero_jo": (
            str(resultat.get("numero_jo"))
            if resultat.get("numero_jo") is not None
            else None
        ),
        "date_publication": resultat.get("date_publication"),
        "service_emetteur": resultat.get("service_emetteur"),
        "page": page,
        "extrait": extrait,
    }

