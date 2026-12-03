"""
Rejoue eval/grand_echantillon_texte_normatif.json (questions générées
automatiquement, voir generer_grand_echantillon.py) à travers le même
harness hit@k/MRR que questions_qui_marchent.json — utile pour comparer
jo_segments (avant) et jo_segments_hybride (après) sur un échantillon plus
large et moins biaisé que les questions choisies à la main.

Usage (depuis /app dans le conteneur service-5-recherche) :
    python -m scripts.run_eval_grand_echantillon
    COLLECTION_QDRANT=jo_segments_hybride ACTIVER_RECHERCHE_HYBRIDE=true python -m scripts.run_eval_grand_echantillon
"""

from pathlib import Path

from eval._eval_commun import executer

FICHIER = Path(__file__).parent.parent / "eval" / "grand_echantillon_texte_normatif.json"

if __name__ == "__main__":
    executer(FICHIER, "grand_echantillon")
