"""
Diagnostic détaillé, étape par étape du pipeline de recherche (Service 5),
sur le lot de questions "qui ne marchent pas" (questions/qui_ne_marchent_pas.json
— questions/qui_marchent.json et questions/qui_ne_marchent_pas.json regroupent
depuis le 2026-07-29 l'ancien lot manuel ET l'ancien grand échantillon, voir
CLAUDE.md).

Contrairement à run_eval_qui_ne_marchent_pas.py (qui ne mesure que le rang
final), ce script rejoue chaque étape interne
de RechercheDocument.rechercher() pour une question donnée et calcule, à
chaque étape, le rang du chunk attendu (et du document attendu) :

    1. Dense seul (embedding vectoriel, top NOMBRE_CANDIDATS)
    2. Sparse seul (BM25, top NOMBRE_CANDIDATS)
    3. Fusion RRF native Qdrant (dense+sparse, top NOMBRE_CANDIDATS)
    4. Index complet avant reranking (fusion + reference_exacte + numero_acte_exact)
    5. Après reranking cross-encoder (appliquer_reranking)
    6. Après départage bypass (departager_bypass_par_document)
    7. Résultat final (score_minimum + tri + top_k) — ce que Service 6 reçoit réellement

Le résultat final (étape 7) est obtenu par un appel direct à
RechercheDocument.rechercher(), donc garanti identique à la production. Les
étapes intermédiaires (1-6) sont reconstruites en appelant les mêmes
méthodes internes, dans le même ordre que rechercher() (voir
app/recherche_document.py), plutôt que de dupliquer leur logique de score.

Usage (depuis /app dans le conteneur service-5-recherche) :
    python -m eval.diagnostic_pipeline_qui_ne_marchent_pas
"""

import concurrent.futures
import copy
import json
from datetime import datetime, timezone
from pathlib import Path

from app.recherche_document import RechercheDocument

DOSSIER_EVAL = Path(__file__).parent
DOSSIER_QUESTIONS = DOSSIER_EVAL / "questions"
DOSSIER_RAPPORTS = DOSSIER_EVAL / "rapports"
NOMBRE_TOP_TEXTES = 3

# Voir _eval_commun.py pour le détail du choix (sûr d'appeler la même
# instance moteur en parallèle depuis plusieurs threads). Ce script est le
# plus lourd par question (7 étapes rejouées, dont un rechercher() complet
# en étape 7) — c'est celui qui profite le plus de la parallélisation.
NOMBRE_THREADS_PARALLELES = 8

JEUX = [
    ("qui_ne_marchent_pas", DOSSIER_QUESTIONS / "qui_ne_marchent_pas.json"),
]


def charger_questions(fichier):
    with open(fichier, encoding="utf-8") as f:
        return json.load(f)


def rang(resultats, expected_chunk_id, expected_document_id):
    """
    (rang_chunk, rang_document, score_au_rang_chunk) en base 1, ou None si absent.
    resultats : liste de dicts avec au moins chunk_id/document_id/score,
    déjà triée du meilleur au moins bon.
    """
    rang_chunk = None
    rang_document = None
    score_chunk = None
    for i, res in enumerate(resultats, start=1):
        if rang_chunk is None and res.get("chunk_id") == expected_chunk_id:
            rang_chunk = i
            score_chunk = res.get("score")
        if rang_document is None and res.get("document_id") == expected_document_id:
            rang_document = i
    return rang_chunk, rang_document, score_chunk


def trier_par_score(index_ou_liste):
    valeurs = list(index_ou_liste.values()) if isinstance(index_ou_liste, dict) else list(index_ou_liste)
    return sorted(valeurs, key=lambda r: float(r.get("score", 0)), reverse=True)


def diagnostiquer_question(moteur, question, expected_chunk_id, expected_document_id):
    """
    Rejoue le pipeline de rechercher() étape par étape pour UNE question et
    renvoie un dict {nom_etape: {rang_chunk, rang_document, score, taille_pool}}
    plus les 3 meilleurs résultats du stade final.
    """
    etapes = {}

    vecteur_question = moteur.vectoriser_question(question)

    # ----- 1. Dense seul -----
    points_denses = moteur.recherche_vectorielle(vecteur_question, None, moteur.nombre_candidats)
    resultats_denses = [moteur.convertir_resultat(p) for p in points_denses]
    rc, rd, sc = rang(resultats_denses, expected_chunk_id, expected_document_id)
    etapes["1_dense_seul"] = {
        "rang_chunk": rc, "rang_document": rd, "score": sc,
        "taille_pool": len(resultats_denses),
    }

    # ----- 2. Sparse seul (BM25) -----
    vecteur_sparse = moteur.vectoriser_question_sparse(question)
    reponse_sparse = moteur.client.query_points(
        collection_name=moteur.collection_name,
        query=vecteur_sparse,
        using=moteur.nom_vecteur_sparse,
        limit=moteur.nombre_candidats,
        with_payload=True,
    )
    resultats_sparse = [moteur.convertir_resultat(p) for p in reponse_sparse.points]
    rc, rd, sc = rang(resultats_sparse, expected_chunk_id, expected_document_id)
    etapes["2_sparse_seul_bm25"] = {
        "rang_chunk": rc, "rang_document": rd, "score": sc,
        "taille_pool": len(resultats_sparse),
    }

    # ----- 3. Fusion RRF native Qdrant (dense+sparse) -----
    points_hybrides = moteur.recherche_hybride(vecteur_question, vecteur_sparse, None, moteur.nombre_candidats)
    resultats_hybrides = [moteur.convertir_resultat(p) for p in points_hybrides]
    rc, rd, sc = rang(resultats_hybrides, expected_chunk_id, expected_document_id)
    etapes["3_fusion_rrf"] = {
        "rang_chunk": rc, "rang_document": rd, "score": sc,
        "taille_pool": len(resultats_hybrides),
    }

    # ----- 4. Index complet avant reranking : fusion + reference_exacte + numero_acte_exact -----
    # Reproduit exactement l'ordre du bloc "if self.activer_recherche_hybride"
    # de rechercher() (voir app/recherche_document.py), en appelant les
    # mêmes méthodes internes plutôt qu'en dupliquant leur logique de score.
    index = {}
    for res in resultats_hybrides:
        cid = res.get("chunk_id")
        if cid and res.get("texte", "").strip():
            res = dict(res)
            res["type_recherche"] = "hybride_rrf"
            index[cid] = res

    correspondances_references = moteur.recherche_par_references(question, None, 50)
    for item_reference in correspondances_references.values():
        res = moteur.convertir_resultat(item_reference["point"])
        if not (res.get("texte", "") or "").strip():
            continue
        cid = res.get("chunk_id")
        if not cid:
            continue
        score_reference = min(float(item_reference.get("idf_score", 0)), 0.95)
        if cid in index:
            index[cid]["type_recherche"] = "hybride_rrf + reference_exacte"
            index[cid]["score"] = max(index[cid].get("score", 0), score_reference)
        else:
            res["type_recherche"] = "reference_exacte"
            res["score"] = score_reference
            index[cid] = res
        index[cid]["bypass_reranker"] = True

    types_acte_devines = moteur.extracteur.deviner_types_acte_par_numero(question)
    for candidat in moteur.extracteur.extraire_candidats_numero_acte(question):
        from qdrant_client.models import FieldCondition, MatchValue, MatchText

        condition_numero = FieldCondition(key="numero_acte", match=MatchValue(value=candidat))
        points_candidat = []
        type_devine = types_acte_devines.get(candidat)
        if type_devine:
            condition_type = FieldCondition(key="titre_document", match=MatchText(text=type_devine))
            filtre_type = moteur._etendre_filtre(None, [condition_numero, condition_type])
            points_candidat = moteur._scroll_filtre_complet(filtre_type)
        if not points_candidat:
            filtre_numero = moteur._etendre_filtre(None, [condition_numero])
            points_candidat = moteur._scroll_filtre_complet(filtre_numero)

        for p in points_candidat:
            res = moteur.convertir_resultat(p)
            if not (res.get("texte", "") or "").strip():
                continue
            cid = res.get("chunk_id")
            res["score"] = 1.0
            res["type_recherche"] = "numero_acte_exact"
            res["bypass_reranker"] = True
            index[cid] = res

    liste_avant_reranking = trier_par_score(index)
    rc, rd, sc = rang(liste_avant_reranking, expected_chunk_id, expected_document_id)
    etapes["4_index_avant_reranking"] = {
        "rang_chunk": rc, "rang_document": rd, "score": sc,
        "taille_pool": len(liste_avant_reranking),
    }

    # ----- 5. Après reranking cross-encoder -----
    reranking_applique = moteur.activer_reranking and not moteur.est_question_factuelle_courte(question)
    if reranking_applique:
        moteur.appliquer_reranking(question, index)
    liste_apres_reranking = trier_par_score(index)
    rc, rd, sc = rang(liste_apres_reranking, expected_chunk_id, expected_document_id)
    etapes["5_apres_reranking"] = {
        "rang_chunk": rc, "rang_document": rd, "score": sc,
        "taille_pool": len(liste_apres_reranking),
        "applique": reranking_applique,
    }

    # ----- 6. Après départage bypass -----
    if moteur.activer_reranking:
        moteur.departager_bypass_par_document(question, index)
    liste_apres_departage = trier_par_score(index)
    rc, rd, sc = rang(liste_apres_departage, expected_chunk_id, expected_document_id)
    etapes["6_apres_departage_bypass"] = {
        "rang_chunk": rc, "rang_document": rd, "score": sc,
        "taille_pool": len(liste_apres_departage),
    }

    # ----- 7. Résultat final : appel direct à rechercher() (= production) -----
    resultats_finaux = moteur.rechercher(question=question, top_k=None, filtres=None)
    rc, rd, sc = rang(resultats_finaux, expected_chunk_id, expected_document_id)
    etapes["7_resultat_final"] = {
        "rang_chunk": rc, "rang_document": rd, "score": sc,
        "taille_pool": len(resultats_finaux),
    }

    top_textes = []
    for res in resultats_finaux[:NOMBRE_TOP_TEXTES]:
        top_textes.append({
            "chunk_id": res.get("chunk_id"),
            "document_id": res.get("document_id"),
            "score": res.get("score"),
            "type_recherche": res.get("type_recherche"),
            "titre_document": res.get("titre_document"),
            "titre_section": res.get("titre_section"),
            "texte": res.get("texte"),
            "est_attendu": res.get("chunk_id") == expected_chunk_id,
        })

    return etapes, top_textes


def executer():
    print("Chargement du modèle d'embedding, du reranker et connexion à Qdrant...")
    moteur = RechercheDocument()
    moteur.charger_modele_si_necessaire()
    moteur.charger_reranker_si_necessaire()
    moteur.charger_modele_sparse_si_necessaire()

    rapport = {
        "horodatage": datetime.now(timezone.utc).isoformat(),
        "jeux": [],
    }

    lignes_md = ["# Diagnostic détaillé — questions qui ne marchent pas (Service 5)\n"]
    lignes_md.append(f"Généré le {datetime.now(timezone.utc).isoformat()}\n")

    for nom_jeu, fichier in JEUX:
        questions = charger_questions(fichier)
        print(f"\n=== {nom_jeu} : {len(questions)} question(s) ===\n")
        lignes_md.append(f"\n## Jeu : `{nom_jeu}` ({len(questions)} question(s))\n")

        details_jeu = []

        # ----- Calcul en parallèle (le plus coûteux : 7 étapes/question) -----
        # Résultats indexés par position d'origine, pour reconstruire le
        # rapport dans l'ordre du fichier source ensuite — l'ordre de
        # complétion des threads n'a pas besoin de coïncider avec ça.
        resultats_par_index = [None] * len(questions)
        with concurrent.futures.ThreadPoolExecutor(max_workers=NOMBRE_THREADS_PARALLELES) as executeur:
            futurs = {
                executeur.submit(
                    diagnostiquer_question, moteur, q["question"],
                    q["expected_chunk_id"], q["expected_document_id"],
                ): i
                for i, q in enumerate(questions)
            }
            for nb_termines, futur in enumerate(concurrent.futures.as_completed(futurs), start=1):
                i = futurs[futur]
                resultats_par_index[i] = futur.result()
                print(f"[{nom_jeu}] {nb_termines}/{len(questions)} traité ({questions[i]['id']})")

        # ----- Construction du rapport, dans l'ordre du fichier source -----
        for q, (etapes, top_textes) in zip(questions, resultats_par_index):
            details_jeu.append({
                "id": q["id"],
                "question": q["question"],
                "expected_chunk_id": q["expected_chunk_id"],
                "expected_document_id": q["expected_document_id"],
                "note_existante": q.get("note", ""),
                "etapes": etapes,
                "top_resultats_final": top_textes,
            })

            # ----- Rendu Markdown pour cette question -----
            lignes_md.append(f"\n### {q['id']} — {q['question']}\n")
            lignes_md.append(f"- Attendu : chunk `{q['expected_chunk_id']}` (document `{q['expected_document_id']}`)\n")
            if q.get("note"):
                lignes_md.append(f"- Note existante : {q['note']}\n")

            lignes_md.append("\n| Étape | Rang chunk | Rang document | Score au rang chunk | Taille pool |")
            lignes_md.append("|---|---|---|---|---|")
            noms_affichage = {
                "1_dense_seul": "1. Dense seul",
                "2_sparse_seul_bm25": "2. Sparse seul (BM25)",
                "3_fusion_rrf": "3. Fusion RRF (dense+sparse)",
                "4_index_avant_reranking": "4. Index avant reranking (+références/numéro exact)",
                "5_apres_reranking": "5. Après reranking cross-encoder",
                "6_apres_departage_bypass": "6. Après départage bypass",
                "7_resultat_final": "7. Résultat final (score_min + tri + top_k)",
            }
            for cle, libelle in noms_affichage.items():
                e = etapes[cle]
                rc = e["rang_chunk"] if e["rang_chunk"] is not None else "MISS"
                rd = e["rang_document"] if e["rang_document"] is not None else "MISS"
                score = f"{e['score']:.3f}" if e.get("score") is not None else "-"
                extra = ""
                if cle == "5_apres_reranking" and not e.get("applique", True):
                    extra = " (reranking sauté : question factuelle courte)"
                lignes_md.append(f"| {libelle}{extra} | {rc} | {rd} | {score} | {e['taille_pool']} |")

            lignes_md.append(f"\n**Top {NOMBRE_TOP_TEXTES} du résultat final :**\n")
            if not top_textes:
                lignes_md.append("_Aucun résultat retourné (résultats_filtres vide)._\n")
            for i, t in enumerate(top_textes, start=1):
                marque = " ⟵ CHUNK ATTENDU" if t["est_attendu"] else ""
                score_str = f"{t['score']:.3f}" if t.get("score") is not None else "-"
                lignes_md.append(
                    f"\n{i}. **[score {score_str} | {t['type_recherche']}]** "
                    f"`{t['document_id']}` / `{t['chunk_id']}`{marque}"
                )
                lignes_md.append(f"   - {t['titre_document']} — {t['titre_section']}")
                texte = (t.get("texte") or "").replace("\n", " ")
                lignes_md.append(f"   - Texte : {texte}")

        rapport["jeux"].append({"nom": nom_jeu, "details": details_jeu})

    horodatage_fichier = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    DOSSIER_RAPPORTS.mkdir(exist_ok=True)

    fichier_json = DOSSIER_RAPPORTS / f"rapport_diagnostic_qui_ne_marchent_pas_{horodatage_fichier}.json"
    with open(fichier_json, "w", encoding="utf-8") as f:
        json.dump(rapport, f, ensure_ascii=False, indent=2)
    print(f"\nRapport JSON écrit dans {fichier_json}")

    fichier_md = DOSSIER_RAPPORTS / f"rapport_diagnostic_qui_ne_marchent_pas_{horodatage_fichier}.md"
    with open(fichier_md, "w", encoding="utf-8") as f:
        f.write("\n".join(lignes_md))
    print(f"Rapport Markdown écrit dans {fichier_md}")

    moteur.fermer()


if __name__ == "__main__":
    executer()
