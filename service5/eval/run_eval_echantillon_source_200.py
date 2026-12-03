"""
Rejoue l'échantillon source de 200 questions générées automatiquement
(questions/echantillon_source_200.json) — le lot brut dont sont issus,
après tri manuel, qui_marchent.json et qui_ne_marchent_pas.json (voir
CLAUDE.md). Sert pour un retest global périodique, pas pour le suivi de
non-régression au quotidien (voir run_eval_qui_marchent.py /
run_eval_qui_ne_marchent_pas.py pour ça).

Usage (depuis /app dans le conteneur service-5-recherche) :
    python -m eval.run_eval_echantillon_source_200
"""

from eval._eval_commun import DOSSIER_QUESTIONS, executer

if __name__ == "__main__":
    executer(
        DOSSIER_QUESTIONS / "echantillon_source_200.json",
        "echantillon_source_200",
    )