"""
Suivi des cas connus pour échouer aujourd'hui : questions_qui_ne_marchent_pas.json.

Sert à repérer quand un correctif fait passer une question au vert par
effet de bord (elle change alors de rang_chunk/rang_document dans le
rapport). Voir CLAUDE.md pour la règle : dès qu'une question ici se met à
marcher, elle est déplacée dans questions_qui_marchent.json et
run_eval_qui_marchent.py est rejoué pour vérifier l'absence de régression.

Usage (depuis /app dans le conteneur service-5-recherche) :
    python -m eval.run_eval_qui_ne_marchent_pas
"""

from eval._eval_commun import DOSSIER_QUESTIONS, executer

if __name__ == "__main__":
    executer(DOSSIER_QUESTIONS / "qui_ne_marchent_pas.json", "qui_ne_marchent_pas")
