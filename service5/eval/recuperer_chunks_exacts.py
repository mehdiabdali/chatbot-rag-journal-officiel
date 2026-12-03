"""
Récupère dans Qdrant le contenu exact des chunks attendus (expected_chunk_id)
pour n'importe quel lot de questions au format des fichiers eval/questions/*.json
(liste d'objets avec au moins "expected_chunk_id" ; "id", "question",
"expected_document_id", "note" sont repris s'ils sont présents).

Utile pour relire à la main le vrai texte d'un chunk attendu (vérifier qu'il
répond bien à la question, repérer un doublon d'ingestion comme g0194 dans
CLAUDE.md, etc.) sans repasser par tout le pipeline de recherche.

Ne charge ni le modèle d'embedding ni le reranker : connexion directe à
Qdrant et scroll filtré sur le payload "chunk_id" (rapide).

Usage (depuis /app dans le conteneur service-5-recherche) :
    python -m eval.recuperer_chunks_exacts qui_ne_marchent_pas.json
    python -m eval.recuperer_chunks_exacts chemin/vers/mon_lot.json --sortie mon_rapport
"""

import argparse
import concurrent.futures
import json
from datetime import datetime, timezone
from pathlib import Path

from qdrant_client import QdrantClient
from qdrant_client.models import Filter, FieldCondition, MatchValue

from config import QDRANT_HOST, QDRANT_PORT, COLLECTION_QDRANT

DOSSIER_EVAL = Path(__file__).parent
DOSSIER_QUESTIONS = DOSSIER_EVAL / "questions"
DOSSIER_RAPPORTS = DOSSIER_EVAL / "rapports"

# I/O-bound (appels réseau Qdrant) : le même principe que les scripts
# CPU-bound de ce dossier s'applique encore mieux ici (voir _eval_commun.py) —
# QdrantClient supporte les appels concurrents depuis plusieurs threads sur
# la même instance.
NOMBRE_THREADS_PARALLELES = 8


def resoudre_chemin_questions(fichier_questions):
    chemin = Path(fichier_questions)
    if chemin.exists():
        return chemin
    chemin_dans_questions = DOSSIER_QUESTIONS / fichier_questions
    if chemin_dans_questions.exists():
        return chemin_dans_questions
    chemin_dans_eval = DOSSIER_EVAL / fichier_questions
    if chemin_dans_eval.exists():
        return chemin_dans_eval
    raise FileNotFoundError(
        f"Fichier introuvable : {fichier_questions} (ni tel quel, ni dans {DOSSIER_QUESTIONS}, ni dans {DOSSIER_EVAL})"
    )


def charger_questions(fichier_questions):
    with open(fichier_questions, encoding="utf-8") as f:
        return json.load(f)


def recuperer_chunk_par_id(client, chunk_id):
    """
    Renvoie la liste des points Qdrant dont le payload "chunk_id" correspond
    exactement. Normalement un seul résultat ; plus d'un signale un doublon
    d'ingestion (voir note g0194 dans CLAUDE.md).
    """
    filtre = Filter(must=[FieldCondition(key="chunk_id", match=MatchValue(value=chunk_id))])
    points, _ = client.scroll(
        collection_name=COLLECTION_QDRANT,
        scroll_filter=filtre,
        limit=10,
        with_payload=True,
        with_vectors=False,
    )
    return points


def executer(fichier_questions, fichier_sortie=None):
    chemin_questions = resoudre_chemin_questions(fichier_questions)
    questions = charger_questions(chemin_questions)

    print(f"Connexion à Qdrant ({QDRANT_HOST}:{QDRANT_PORT}, collection {COLLECTION_QDRANT})...")
    client = QdrantClient(host=QDRANT_HOST, port=QDRANT_PORT)

    print(f"{len(questions)} question(s) à traiter depuis {chemin_questions.name} ({NOMBRE_THREADS_PARALLELES} en parallèle)\n")

    def _traiter_question(q):
        expected_chunk_id = q.get("expected_chunk_id")
        expected_document_id = q.get("expected_document_id")
        identifiant = q.get("id", "?")

        if not expected_chunk_id:
            return {
                "id": identifiant,
                "question": q.get("question"),
                "expected_chunk_id": expected_chunk_id,
                "expected_document_id": expected_document_id,
                "note": q.get("note", ""),
                "trouve": False,
                "nombre_correspondances": 0,
                "chunks": [],
            }, "pas de expected_chunk_id, ignoré"

        points = recuperer_chunk_par_id(client, expected_chunk_id)

        chunks = []
        for p in points:
            payload = p.payload or {}
            chunks.append({
                "document_id": payload.get("document_id"),
                "titre_document": payload.get("titre_document"),
                "titre_section": payload.get("titre_section"),
                "type_document": payload.get("type_acte") or payload.get("type_document"),
                "numero_jo": payload.get("numero_jo"),
                "date_publication": payload.get("date_publication"),
                "ordre": payload.get("ordre"),
                "texte": payload.get("texte"),
            })

        document_id_coherent = all(
            c["document_id"] == expected_document_id for c in chunks
        ) if chunks else None

        marque = "OK" if chunks else "MISS"
        if chunks and len(chunks) > 1:
            marque = f"DOUBLON x{len(chunks)}"
        elif chunks and document_id_coherent is False:
            marque = "document_id INCOHERENT"

        return {
            "id": identifiant,
            "question": q.get("question"),
            "expected_chunk_id": expected_chunk_id,
            "expected_document_id": expected_document_id,
            "note": q.get("note", ""),
            "trouve": bool(chunks),
            "nombre_correspondances": len(chunks),
            "document_id_coherent": document_id_coherent,
            "chunks": chunks,
        }, marque

    resultats_par_index = [None] * len(questions)
    with concurrent.futures.ThreadPoolExecutor(max_workers=NOMBRE_THREADS_PARALLELES) as executeur:
        futurs = {executeur.submit(_traiter_question, q): i for i, q in enumerate(questions)}
        for nb_termines, futur in enumerate(concurrent.futures.as_completed(futurs), start=1):
            i = futurs[futur]
            resultat, marque = futur.result()
            resultats_par_index[i] = resultat
            print(f"[{nb_termines}/{len(questions)}] {resultat['id']} {resultat.get('expected_chunk_id') or ''} -> {marque}")

    resultats = resultats_par_index
    client.close()

    horodatage = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    base_nom = fichier_sortie or f"chunks_exacts_{chemin_questions.stem}_{horodatage}"
    DOSSIER_RAPPORTS.mkdir(exist_ok=True)

    fichier_json = DOSSIER_RAPPORTS / f"{base_nom}.json"
    with open(fichier_json, "w", encoding="utf-8") as f:
        json.dump(
            {
                "horodatage": datetime.now(timezone.utc).isoformat(),
                "fichier_source": chemin_questions.name,
                "resultats": resultats,
            },
            f,
            ensure_ascii=False,
            indent=2,
        )
    print(f"\nRapport JSON écrit dans {fichier_json}")

    lignes_md = [f"# Chunks exacts — {chemin_questions.name}\n"]
    lignes_md.append(f"Généré le {datetime.now(timezone.utc).isoformat()}\n")
    for r in resultats:
        lignes_md.append(f"\n## {r['id']} — {r.get('question') or ''}\n")
        lignes_md.append(f"- expected_chunk_id : `{r['expected_chunk_id']}`")
        lignes_md.append(f"- expected_document_id : `{r['expected_document_id']}`")
        if r.get("note"):
            lignes_md.append(f"- Note : {r['note']}")
        if not r["trouve"]:
            lignes_md.append("\n**Introuvable dans Qdrant.**\n")
            continue
        if r["nombre_correspondances"] > 1:
            lignes_md.append(
                f"\n**Attention : {r['nombre_correspondances']} points partagent ce chunk_id (doublon d'ingestion).**\n"
            )
        if r.get("document_id_coherent") is False:
            lignes_md.append(
                "\n**Attention : le document_id trouvé ne correspond pas à expected_document_id.**\n"
            )
        for i, c in enumerate(r["chunks"], start=1):
            prefixe = f" (correspondance {i})" if r["nombre_correspondances"] > 1 else ""
            lignes_md.append(f"\n### Chunk{prefixe}\n")
            lignes_md.append(f"- document_id : `{c['document_id']}`")
            lignes_md.append(f"- {c['titre_document']} — {c['titre_section']}")
            lignes_md.append(f"- type : {c['type_document']} | numero_jo : {c['numero_jo']} | date_publication : {c['date_publication']} | ordre : {c['ordre']}")
            texte = (c.get("texte") or "").replace("\n", " ")
            lignes_md.append(f"\n> {texte}\n")

    fichier_md = DOSSIER_RAPPORTS / f"{base_nom}.md"
    with open(fichier_md, "w", encoding="utf-8") as f:
        f.write("\n".join(lignes_md))
    print(f"Rapport Markdown écrit dans {fichier_md}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "fichier_questions",
        help="Chemin vers le fichier JSON du lot de questions (ou juste le nom si le fichier est dans eval/questions/)",
    )
    parser.add_argument(
        "--sortie",
        help="Nom de base des fichiers de rapport (sans extension), défaut : chunks_exacts_<nom_fichier>_<horodatage>",
    )
    args = parser.parse_args()
    executer(args.fichier_questions, args.sortie)
