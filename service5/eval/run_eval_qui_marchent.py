"""
Suite de non-régression du retrieval Service 5 : questions_qui_marchent.json.

À faire passer à chaque changement touchant la recherche (accents,
mots-clés, reranking, index Qdrant...). Voir CLAUDE.md pour la règle : dès
qu'une question de questions_qui_ne_marchent_pas.json se met à marcher, elle
est déplacée ici et ce script est rejoué pour vérifier l'absence de
régression sur le reste.

Usage (depuis /app dans le conteneur service-5-recherche) :
    python -m eval.run_eval_qui_marchent
"""

from eval._eval_commun import DOSSIER_QUESTIONS, executer

if __name__ == "__main__":
    executer(DOSSIER_QUESTIONS / "qui_marchent.json", "qui_marchent")
