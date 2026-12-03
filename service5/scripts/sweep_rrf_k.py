"""
Expérience ponctuelle (branche test/rrf-k-tuning) : mesure l'effet de la
constante k du RRF (self.rrf_k, voir RRF_K dans config.py et
recherche_hybride() dans app/recherche_document.py) sur le gros échantillon
de 200 questions, en réutilisant la même instance de RechercheDocument (donc
les modèles dense/sparse/reranker ne sont chargés qu'une seule fois) pour
comparer plusieurs valeurs de k sans payer le coût de rechargement à chaque
run.

Usage (depuis /app dans le conteneur service-5-recherche, doit pointer sur
la collection hybride) :
    COLLECTION_QDRANT=jo_segments_hybride ACTIVER_RECHERCHE_HYBRIDE=true \
        python -m scripts.sweep_rrf_k
"""

import json
from datetime import datetime, timezone
from pathlib import Path

from app.recherche_document import RechercheDocument
from eval._eval_commun import DOSSIER_EVAL, charger_questions, hit_at_k, mrr, rang_premiere_correspondance

FICHIER_QUESTIONS = Path(__file__).parent.parent / "eval" / "grand_echantillon_texte_normatif.json"
VALEURS_K = [2, 10, 20, 60, 100]
TOP_K_MAX = 10


def evaluer_pour_k(moteur, questions, k):
    moteur.rrf_k = k

    rangs_chunk = []
    rangs_document = []

    for q in questions:
        resultats = moteur.rechercher(question=q["question"], top_k=TOP_K_MAX, filtres=None)
        rc, rd = rang_premiere_correspondance(
            resultats, q["expected_chunk_id"], q["expected_document_id"]
        )
        rangs_chunk.append(rc)
        rangs_document.append(rd)

    return {
        "k": k,
        "chunk": {
            "hit@1": hit_at_k(rangs_chunk, 1),
            "hit@3": hit_at_k(rangs_chunk, 3),
            "hit@5": hit_at_k(rangs_chunk, 5),
            "hit@10": hit_at_k(rangs_chunk, 10),
            "mrr": mrr(rangs_chunk),
        },
        "document": {
            "hit@1": hit_at_k(rangs_document, 1),
            "hit@3": hit_at_k(rangs_document, 3),
            "hit@5": hit_at_k(rangs_document, 5),
            "hit@10": hit_at_k(rangs_document, 10),
            "mrr": mrr(rangs_document),
        },
    }


def main():
    questions = charger_questions(FICHIER_QUESTIONS)
    print(f"{len(questions)} questions, k testés : {VALEURS_K}\n")

    print("Chargement des modèles (dense + sparse + reranker)...")
    moteur = RechercheDocument(nombre_max_resultats=TOP_K_MAX)
    moteur.charger_modele_si_necessaire()
    moteur.charger_modele_sparse_si_necessaire()
    if moteur.activer_reranking:
        moteur.charger_reranker_si_necessaire()
    print("Modèles chargés.\n")

    resultats_par_k = []
    for k in VALEURS_K:
        print(f"--- k={k} ---")
        r = evaluer_pour_k(moteur, questions, k)
        resultats_par_k.append(r)
        print(
            f"  chunk    hit@1={r['chunk']['hit@1']:.0%} hit@3={r['chunk']['hit@3']:.0%} "
            f"hit@5={r['chunk']['hit@5']:.0%} hit@10={r['chunk']['hit@10']:.0%} MRR={r['chunk']['mrr']:.3f}"
        )
        print(
            f"  document hit@1={r['document']['hit@1']:.0%} hit@3={r['document']['hit@3']:.0%} "
            f"hit@5={r['document']['hit@5']:.0%} hit@10={r['document']['hit@10']:.0%} MRR={r['document']['mrr']:.3f}"
        )

    print("\n=== Résumé comparatif (niveau chunk exact) ===")
    print(f"{'k':<6}{'hit@1':<8}{'hit@3':<8}{'hit@5':<8}{'hit@10':<8}{'MRR':<8}")
    for r in resultats_par_k:
        c = r["chunk"]
        print(f"{r['k']:<6}{c['hit@1']:<8.0%}{c['hit@3']:<8.0%}{c['hit@5']:<8.0%}{c['hit@10']:<8.0%}{c['mrr']:<8.3f}")

    print("\n=== Résumé comparatif (niveau document) ===")
    print(f"{'k':<6}{'hit@1':<8}{'hit@3':<8}{'hit@5':<8}{'hit@10':<8}{'MRR':<8}")
    for r in resultats_par_k:
        d = r["document"]
        print(f"{r['k']:<6}{d['hit@1']:<8.0%}{d['hit@3']:<8.0%}{d['hit@5']:<8.0%}{d['hit@10']:<8.0%}{d['mrr']:<8.3f}")

    horodatage = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    fichier_rapport = DOSSIER_EVAL / f"rapport_sweep_rrf_k_{horodatage}.json"
    with open(fichier_rapport, "w", encoding="utf-8") as f:
        json.dump(
            {"horodatage": datetime.now(timezone.utc).isoformat(), "resultats": resultats_par_k},
            f,
            ensure_ascii=False,
            indent=2,
        )
    print(f"\nRapport écrit dans {fichier_rapport}")


if __name__ == "__main__":
    main()
