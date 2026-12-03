
"""
Ce fichier sert à mettre à jour les chemins MinIO dans Qdrant pour les annonces et les textes normatifs.
il lit les données depuis la base de données SQL et met à jour les documents correspondants dans Qdrant.

"""

import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from qdrant_client import QdrantClient
from qdrant_client.models import (
    FieldCondition,
    Filter,
    FilterSelector,
    MatchValue,
    MatchAny,
    PayloadSchemaType,
)


# ------------------------------------------------------------
# Configuration
# ------------------------------------------------------------
load_dotenv()

env_orchestration = Path(__file__).resolve().parents[1] / "rag-jo-orchestration" / ".env"
if env_orchestration.exists():
    load_dotenv(env_orchestration, override=False)

DATABASE_URL = os.getenv("DATABASE_URL")
if not DATABASE_URL:
    raise ValueError("DATABASE_URL introuvable. Vérifie ton fichier .env")

# Depuis Windows, on utilise localhost.
DATABASE_URL = DATABASE_URL.replace("host.docker.internal", "localhost")

QDRANT_HOST = os.getenv("QDRANT_HOST", "localhost")
QDRANT_HOST = QDRANT_HOST.replace("jo_qdrant", "localhost")
QDRANT_HOST = QDRANT_HOST.replace("host.docker.internal", "localhost")

QDRANT_PORT = int(os.getenv("QDRANT_PORT", "6333"))
COLLECTION_QDRANT = os.getenv("COLLECTION_QDRANT", "jo_segments")

moteur = create_engine(DATABASE_URL)
qdrant = QdrantClient(host=QDRANT_HOST, port=QDRANT_PORT)


# ------------------------------------------------------------
# Outils Qdrant
# ------------------------------------------------------------
def creer_index_document_id():
    try:
        qdrant.create_payload_index(
            collection_name=COLLECTION_QDRANT,
            field_name="document_id",
            field_schema=PayloadSchemaType.KEYWORD,
            wait=True,
        )
    except Exception:
        # L'index existe peut-être déjà.
        pass


def decouper_liste(elements, taille=200):
    for debut in range(0, len(elements), taille):
        yield elements[debut:debut + taille]


def mettre_a_jour_documents(document_ids, metadonnees):
    if not document_ids:
        return

    if len(document_ids) == 1:
        condition = FieldCondition(
            key="document_id",
            match=MatchValue(value=document_ids[0]),
        )
    else:
        condition = FieldCondition(
            key="document_id",
            match=MatchAny(any=document_ids),
        )

    filtre = Filter(must=[condition])

    try:
        qdrant.set_payload(
            collection_name=COLLECTION_QDRANT,
            payload=metadonnees,
            points=filtre,
            wait=True,
        )
    except TypeError:
        qdrant.set_payload(
            collection_name=COLLECTION_QDRANT,
            payload=metadonnees,
            points_selector=FilterSelector(filter=filtre),
            wait=True,
        )


# ------------------------------------------------------------
# 1) Mise à jour des annonces
# document_id Qdrant attendu : annonce_7, annonce_13, etc.
# chemin MinIO SQL : journal_officiels.pdf_path via tr_jo_annonces
# ------------------------------------------------------------
def maj_annonces():
    requete = text("""
        SELECT DISTINCT ON (a.id)
            a.id AS id,
            jo.pdf_path AS chemin_minio,
            jo.number AS numero_jo,
            jo.date_publication AS date_publication,
            ta.nom AS type_acte
        FROM public.annonces a
        JOIN public.tr_jo_annonces tr ON tr.annonce_id = a.id
        JOIN public.journal_officiels jo ON jo.id = tr.jo_id
        LEFT JOIN public.type_annonces ta ON ta.id = a.type_annonce_id
        WHERE jo.pdf_path IS NOT NULL
        ORDER BY a.id, jo.date_publication DESC, jo.id DESC
    """)

    with moteur.connect() as connexion:
        lignes = connexion.execute(requete).fetchall()

    total = len(lignes)
    groupes = {}

    for ligne in lignes:
        chemin = ligne.chemin_minio
        if not chemin:
            continue

        numero_jo = str(ligne.numero_jo) if ligne.numero_jo else None
        date_publication = str(ligne.date_publication) if ligne.date_publication else None
        type_acte = ligne.type_acte

        cle = (
            chemin,
            numero_jo,
            date_publication,
            type_acte,
        )

        document_id = f"annonce_{ligne.id}"
        groupes.setdefault(cle, []).append(document_id)

    avec_chemin = 0
    total_groupes = len(groupes)

    for index, (cle, document_ids) in enumerate(groupes.items(), start=1):
        chemin, numero_jo, date_publication, type_acte = cle

        metadonnees = {
            "chemin_minio": chemin,
            "numero_jo": numero_jo,
            "type_acte": type_acte or "annonce",
            "date_publication": date_publication,
        }

        for bloc_ids in decouper_liste(document_ids, taille=200):
            mettre_a_jour_documents(bloc_ids, metadonnees)
            avec_chemin += len(bloc_ids)

        if index % 20 == 0 or index == total_groupes:
            print(
                f"Groupes annonces traités : {index}/{total_groupes} | "
                f"annonces mises à jour : {avec_chemin}"
            )

    print("Annonces lues :", total)
    print("Annonces mises à jour avec chemin_minio :", avec_chemin)


# ------------------------------------------------------------
# 2) Mise à jour des textes normatifs
# document_id Qdrant attendu : texte_normatif_23, texte_normatif_8, etc.
# chemin MinIO SQL : journal_officiels.pdf_path via number_jo
# ------------------------------------------------------------
def maj_textes_normatifs():
    requete = text("""
        SELECT DISTINCT ON (tn.id)
            tn.id AS id,
            tn.number_jo AS numero_jo,
            tn.number AS numero_acte,
            tn.ministry_name AS service_emetteur,
            tt.name AS type_acte,
            tn.created_at AS date_publication,
            jo.pdf_path AS chemin_minio
        FROM public.text_normatifs tn
        LEFT JOIN public.type_texts tt ON tt.id = tn.type_text_id
        LEFT JOIN public.journal_officiels jo
            ON jo.number::text = tn.number_jo::text
            OR ltrim(jo.number::text, '0') = ltrim(tn.number_jo::text, '0')
        WHERE jo.pdf_path IS NOT NULL
            -- Exclut les 99 lignes de données de test synthétiques
            -- injectées avant le vrai import (jo_id NULL, dates en 2026,
            -- contenu générique répété — voir vérification manuelle).
            -- Sans cette exclusion, la jointure de secours ci-dessus leur
            -- attribue parfois un vrai chemin_minio par coïncidence sur
            -- number_jo, ce qui rattache un vrai PDF à du faux contenu.
            AND tn.id > 99
        ORDER BY tn.id, jo.date_publication DESC, jo.id DESC
    """)

    with moteur.connect() as connexion:
        lignes = connexion.execute(requete).fetchall()

    total = len(lignes)
    groupes = {}

    for ligne in lignes:
        chemin = ligne.chemin_minio
        if not chemin:
            continue

        numero_jo = str(ligne.numero_jo) if ligne.numero_jo else None
        numero_acte = str(ligne.numero_acte) if ligne.numero_acte else None
        date_publication = str(ligne.date_publication) if ligne.date_publication else None
        type_acte = ligne.type_acte
        service_emetteur = ligne.service_emetteur

        cle = (
            chemin,
            numero_jo,
            numero_acte,
            date_publication,
            type_acte,
            service_emetteur,
        )

        document_id = f"texte_normatif_{ligne.id}"
        groupes.setdefault(cle, []).append(document_id)

    avec_chemin = 0
    total_groupes = len(groupes)

    for index, (cle, document_ids) in enumerate(groupes.items(), start=1):
        chemin, numero_jo, numero_acte, date_publication, type_acte, service_emetteur = cle

        metadonnees = {
            "chemin_minio": chemin,
            "numero_jo": numero_jo,
            "numero_acte": numero_acte,
            "type_acte": type_acte or "texte normatif",
            "service_emetteur": service_emetteur,
            "date_publication": date_publication,
        }

        for bloc_ids in decouper_liste(document_ids, taille=200):
            mettre_a_jour_documents(bloc_ids, metadonnees)
            avec_chemin += len(bloc_ids)

        if index % 20 == 0 or index == total_groupes:
            print(
                f"Groupes textes normatifs traités : {index}/{total_groupes} | "
                f"textes normatifs mis à jour : {avec_chemin}"
            )

    print("Textes normatifs lus :", total)
    print("Textes normatifs mis à jour avec chemin_minio :", avec_chemin)


# ------------------------------------------------------------
# Main
# ------------------------------------------------------------
def main():
    print("DATABASE_URL utilisée :", DATABASE_URL)
    print("Collection Qdrant utilisée :", COLLECTION_QDRANT)
    print("Qdrant :", QDRANT_HOST, QDRANT_PORT)
    print()

    if not qdrant.collection_exists(collection_name=COLLECTION_QDRANT):
        raise ValueError(f"La collection Qdrant '{COLLECTION_QDRANT}' n'existe pas.")

    print("Création/vérification de l'index document_id...")
    creer_index_document_id()
    print()

    print("=== Mise à jour chemin_minio des annonces ===")
    maj_annonces()

    print()
    print("=== Mise à jour chemin_minio des textes normatifs ===")
    maj_textes_normatifs()

    print()
    print("Mise à jour terminée.")


if __name__ == "__main__":
    main()