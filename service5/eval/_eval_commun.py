"""
Logique commune aux deux scripts d'évaluation du retrieval du Service 5
(run_eval_qui_marchent.py et run_eval_qui_ne_marchent_pas.py) : chargement
des questions, calcul des rangs/métriques, écriture du rapport. Chaque
script d'entrée reste un fichier séparé et directement exécutable (voir
CLAUDE.md pour la règle de mise à jour des deux jeux de questions) ; ce
module évite juste de dupliquer deux fois la même mesure.
"""

import concurrent.futures
import json
import statistics
from datetime import datetime, timezone
from pathlib import Path

from app.recherche_document import RechercheDocument

DOSSIER_EVAL = Path(__file__).parent
DOSSIER_QUESTIONS = DOSSIER_EVAL / "questions"
DOSSIER_RAPPORTS = DOSSIER_EVAL / "rapports"
TOP_K_MAX = 10

# Historique de réglage (2026-08-03) :
# - 8 threads, torch par défaut (~5 threads internes/appel) : ~21s/question
#   mesuré — 5x8=40 threads pour ~10 coeurs, grosse sur-souscription.
# - 8 threads + torch.set_num_threads(1) : ~14s/question — mieux mais
#   encore 2x plus lent que le séquentiel d'origine (~7,2s/question,
#   417 questions en ~50 min, avant toute parallélisation).
# - Théorie retenue : au-delà d'un certain nombre de threads Python
#   concurrents, une sérialisation cachée quelque part dans le pipeline
#   (ONNX Runtime du modèle sparse et/ou CrossEncoder partagés entre
#   threads, verrous internes non identifiés) annule le gain de
#   parallélisme et n'ajoute que de l'overhead.
# - 3 threads, torch par défaut : configuration actuelle, à valider — pari
#   qu'un degré de parallélisme plus modeste (3x5=15 threads pour 10
#   coeurs, sur-souscription légère) suffit à masquer la latence I/O
#   (appels réseau Qdrant) sans retomber dans la contention sévère du
#   palier à 8. Si ça ne bat pas le séquentiel non plus, repasser à 1
#   (voir historique ci-dessus) plutôt que de continuer à deviner.
NOMBRE_THREADS_PARALLELES = 3


def charger_questions(fichier_questions):
    with open(fichier_questions, encoding="utf-8") as f:
        return json.load(f)


def rang_premiere_correspondance(resultats, expected_chunk_id, expected_document_id):
    """
    Renvoie (rang_chunk, rang_document) en base 1, ou None si absent des
    résultats retournés. rang_chunk exige le chunk_id exact ; rang_document
    accepte n'importe quel chunk du bon document (plus tolérant).
    """
    rang_chunk = None
    rang_document = None
    for i, res in enumerate(resultats, start=1):
        if rang_chunk is None and res.get("chunk_id") == expected_chunk_id:
            rang_chunk = i
        if rang_document is None and res.get("document_id") == expected_document_id:
            rang_document = i
    return rang_chunk, rang_document


def hit_at_k(rangs, k):
    pertinents = [r for r in rangs if r is not None and r <= k]
    return len(pertinents) / len(rangs) if rangs else 0.0


def mrr(rangs):
    scores = [1.0 / r if r is not None else 0.0 for r in rangs]
    return statistics.mean(scores) if scores else 0.0


def _evaluer_question(moteur, q):
    """Exécute rechercher() pour une question et calcule ses métriques — unité de travail soumise au pool de threads."""
    resultats = moteur.rechercher(
        question=q["question"], top_k=TOP_K_MAX, filtres=None
    )
    rc, rd = rang_premiere_correspondance(
        resultats, q["expected_chunk_id"], q["expected_document_id"]
    )
    meilleur_score = resultats[0]["score"] if resultats else None
    detail = {
        "id": q["id"],
        "question": q["question"],
        "rang_chunk": rc,
        "rang_document": rd,
        "meilleur_score": meilleur_score,
        "note": q.get("note", ""),
    }
    return rc, rd, detail


def executer(fichier_questions, nom_jeu):
    """
    Lance l'évaluation complète sur un jeu de questions donné et écrit le
    rapport détaillé dans eval/rapport_<nom_jeu>_<horodatage>.json.

    Questions traitées en parallèle (NOMBRE_THREADS_PARALLELES threads) —
    l'ordre d'affichage suit donc l'ordre de complétion, pas l'ordre du
    fichier source, mais rangs_chunk/rangs_document/details restent
    reconstitués dans l'ordre d'origine pour le rapport final.
    """
    questions = charger_questions(fichier_questions)

    print(f"Jeu de questions : {nom_jeu} ({Path(fichier_questions).name})")
    print("Chargement du modèle d'embedding et connexion à Qdrant...")
    moteur = RechercheDocument(nombre_max_resultats=TOP_K_MAX)
    moteur.charger_modele_si_necessaire()

    print(f"\n{len(questions)} questions à évaluer (top_k={TOP_K_MAX}, {NOMBRE_THREADS_PARALLELES} en parallèle)\n")
    print(f"{'PROGR.':<8}{'ID':<5} {'CHUNK':<8} {'DOC':<8} {'SCORE':<8} QUESTION")
    print("-" * 100)

    resultats_par_index = [None] * len(questions)
    with concurrent.futures.ThreadPoolExecutor(max_workers=NOMBRE_THREADS_PARALLELES) as executeur:
        futurs = {
            executeur.submit(_evaluer_question, moteur, q): i
            for i, q in enumerate(questions)
        }
        for nb_termines, futur in enumerate(concurrent.futures.as_completed(futurs), start=1):
            i = futurs[futur]
            rc, rd, detail = futur.result()
            resultats_par_index[i] = (rc, rd, detail)

            marque_chunk = str(rc) if rc else "MISS"
            marque_doc = str(rd) if rd else "MISS"
            score_str = f"{detail['meilleur_score']:.3f}" if detail["meilleur_score"] is not None else "-"
            print(
                f"[{nb_termines}/{len(questions)}] {detail['id']:<5} {marque_chunk:<8} "
                f"{marque_doc:<8} {score_str:<8} {detail['question'][:75]}"
            )

    rangs_chunk = [r[0] for r in resultats_par_index]
    rangs_document = [r[1] for r in resultats_par_index]
    details = [r[2] for r in resultats_par_index]

    print("-" * 100)
    print("\n=== Résumé (niveau chunk exact) ===")
    print(f"hit@1  : {hit_at_k(rangs_chunk, 1):.0%}")
    print(f"hit@3  : {hit_at_k(rangs_chunk, 3):.0%}")
    print(f"hit@5  : {hit_at_k(rangs_chunk, 5):.0%}")
    print(f"hit@10 : {hit_at_k(rangs_chunk, 10):.0%}")
    print(f"MRR    : {mrr(rangs_chunk):.3f}")

    print("\n=== Résumé (niveau document, plus tolérant) ===")
    print(f"hit@1  : {hit_at_k(rangs_document, 1):.0%}")
    print(f"hit@3  : {hit_at_k(rangs_document, 3):.0%}")
    print(f"hit@5  : {hit_at_k(rangs_document, 5):.0%}")
    print(f"hit@10 : {hit_at_k(rangs_document, 10):.0%}")
    print(f"MRR    : {mrr(rangs_document):.3f}")
    for k in range (1, TOP_K_MAX + 1):
        print(f"hit@{k}  : {hit_at_k(rangs_chunk, k):.0%}")

    rapport = {
        "horodatage": datetime.now(timezone.utc).isoformat(),
        "jeu": nom_jeu,
        "nombre_questions": len(questions),
        "top_k_max": TOP_K_MAX,
        "resume_chunk": {
            "hit@1": hit_at_k(rangs_chunk, 1),
            "hit@3": hit_at_k(rangs_chunk, 3),
            "hit@5": hit_at_k(rangs_chunk, 5),
            "hit@10": hit_at_k(rangs_chunk, 10),
            "mrr": mrr(rangs_chunk),
        },
        "resume_document": {
            "hit@1": hit_at_k(rangs_document, 1),
            "hit@3": hit_at_k(rangs_document, 3),
            "hit@5": hit_at_k(rangs_document, 5),
            "hit@10": hit_at_k(rangs_document, 10),
            "mrr": mrr(rangs_document),
        },
        "details": details,
    }

    horodatage_fichier = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    DOSSIER_RAPPORTS.mkdir(exist_ok=True)
    fichier_rapport = DOSSIER_RAPPORTS / f"rapport_{nom_jeu}_{horodatage_fichier}.json"
    with open(fichier_rapport, "w", encoding="utf-8") as f:
        json.dump(rapport, f, ensure_ascii=False, indent=2)
    print(f"\nRapport détaillé écrit dans {fichier_rapport}")
