"""
Exécute les cas limites (eval/questions/cas_limites.json) contre RechercheDocument.

Contrairement à run_eval_qui_marchent.py/run_eval_qui_ne_marchent_pas.py
(hit@k/MRR sur des questions à réponse connue),
ce script vérifie des COMPORTEMENTS attendus :
- "abstention" / "ambigu_ou_abstention" : le service ne doit renvoyer aucun
  résultat (ou un résultat de score très faible) ;
- "reponse_texte_normatif_XXXX" (ou tout préfixe "reponse_") : le service
  doit renvoyer le document_id indiqué par expected_document_id.

Usage (depuis /app dans le conteneur service-5-recherche) :
    python -m eval.run_cas_limites
"""

import concurrent.futures
import json
from pathlib import Path

from app.recherche_document import RechercheDocument

DOSSIER_EVAL = Path(__file__).parent
FICHIER_CAS = DOSSIER_EVAL / "questions" / "cas_limites.json"

# Voir _eval_commun.py pour le détail du choix (RechercheDocument.rechercher()
# est sûr à appeler en parallèle depuis plusieurs threads sur la même instance).
NOMBRE_THREADS_PARALLELES = 8


def charger_cas():
    with open(FICHIER_CAS, encoding="utf-8") as f:
        return json.load(f)


def _evaluer_cas(moteur, cas):
    resultats = moteur.rechercher(question=cas["question"], top_k=5, filtres=None)
    meilleur_score = resultats[0]["score"] if resultats else None
    doc_trouve = resultats[0].get("document_id") if resultats else None

    comportement = cas["comportement_attendu"]

    if comportement in ("abstention", "ambigu_ou_abstention"):
        ok = len(resultats) == 0
    elif comportement.startswith("reponse_"):
        ok = doc_trouve == cas.get("expected_document_id")
    else:
        ok = None

    return ok, comportement, meilleur_score, doc_trouve


def main():
    cas_limites = charger_cas()

    moteur = RechercheDocument()
    moteur.charger_modele_si_necessaire()

    print(f"\n{len(cas_limites)} cas limites à évaluer ({NOMBRE_THREADS_PARALLELES} en parallèle)\n")
    print(f"{'PROGR.':<8}{'ID':<5} {'OK':<4} {'ATTENDU':<22} {'SCORE':<8} {'DOC_TROUVE':<20} QUESTION")
    print("-" * 110)

    nb_ok = 0

    with concurrent.futures.ThreadPoolExecutor(max_workers=NOMBRE_THREADS_PARALLELES) as executeur:
        futurs = {executeur.submit(_evaluer_cas, moteur, cas): cas for cas in cas_limites}
        for nb_termines, futur in enumerate(concurrent.futures.as_completed(futurs), start=1):
            cas = futurs[futur]
            ok, comportement, meilleur_score, doc_trouve = futur.result()

            if ok:
                nb_ok += 1

            marque = "OK" if ok else ("??" if ok is None else "XX")
            score_str = f"{meilleur_score:.3f}" if meilleur_score is not None else "-"
            print(
                f"[{nb_termines}/{len(cas_limites)}] {cas['id']:<5} {marque:<4} {comportement:<22} {score_str:<8} "
                f"{str(doc_trouve):<20} {cas['question'][:50]}"
            )

    print("-" * 110)
    print(f"\n{nb_ok}/{len(cas_limites)} cas limites conformes au comportement attendu")


if __name__ == "__main__":
    main()
