"""
Service 1 - Mapping SQL des documents du Journal Officiel.

Décrit les sources SQL que le Service 1 doit lire dans PostgreSQL.

Il y a deux sources : les textes normatifs (lois, décrets, arrêtés...) et les annonces (avis de perte, appels d'offres...).


Chaque source contient :
- type_document : nom utilisé dans le pipeline RAG ;
- colonne_id : colonne utilisée pour lire les données par lots ;
- requete_base : requête SQL qui récupère les textes et les métadonnées.

Règle importante :
Toutes les requêtes doivent retourner les mêmes alias de colonnes :
- id
- titre
- texte
- type_acte
- numero_jo
- numero_acte
- service_emetteur
- date_publication
- chemin_minio

Ce fichier sert à dire au service 1 comment récupérer les documents depuis la base PostgreSQL
quelles colonnes recup, comment les renommer et quel type de doc c'est
    
Grâce à cette règle, le reste du code peut traiter les textes normatifs
et les annonces de la même manière, même si les tables SQL d'origine
sont différentes.

"""

# ---------- Source 1 : textes normatifs (lois, décrets, arrêtés...) ----------
TEXTE_NORMATIF = {
    "type_document": "texte normatif",
    "colonne_id": "id",

    "requete_base": """
        SELECT
            tn.id,
            tn.title            AS titre,
            tn.content          AS texte,
            tt.name             AS type_acte,
            jo.number           AS numero_jo,
            tn.number           AS numero_acte,
            tn.ministry_name    AS service_emetteur,
            jo.date_publication AS date_publication,
            jo.pdf_path         AS chemin_minio
        FROM public.text_normatifs tn
        LEFT JOIN public.journal_officiels jo ON jo.id = tn.jo_id
        LEFT JOIN public.type_texts tt        ON tt.id = tn.type_text_id
    """,
}


# ---------- Source 2 : annonces (avis de perte, appels d'offres...) ----------
ANNONCE = {
    "type_document": "annonce",
    "colonne_id": "id",

    "requete_base": """
        SELECT DISTINCT ON (a.id)
            a.id,
            a.title             AS titre,
            a.content           AS texte,
            ta.nom              AS type_acte,
            jo.number           AS numero_jo,
            NULL                AS numero_acte,
            NULL                AS service_emetteur,
            jo.date_publication AS date_publication,
            jo.pdf_path         AS chemin_minio
        FROM public.annonces a
        JOIN public.tr_jo_annonces link ON link.annonce_id = a.id
        JOIN public.journal_officiels jo ON jo.id = link.jo_id
        LEFT JOIN public.type_annonces ta ON ta.id = a.type_annonce_id
        ORDER BY a.id, jo.date_publication DESC
    """,
}

# on regroupe les sources dans une liste pour pouvoir les traiter de manière uniforme
SOURCES = [TEXTE_NORMATIF, ANNONCE]