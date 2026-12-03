"""
Génère un grand jeu de questions gold (échantillon aléatoire, texte
normatif) pour mesurer la fiabilité du retrieval à plus grande échelle que
questions_qui_marchent.json/questions_qui_ne_marchent_pas.json (37
questions choisies à la main).

Principe : on tire au hasard N chunks "texte normatif" du corpus, et pour
chacun on demande à Groq de générer UNE question naturelle dont la réponse
se trouve exactement dans ce chunk — l'expected_chunk_id/expected_document_id
sont donc connus par construction, pas besoin de les vérifier à la main.

Nécessite GROQ_API_KEY dans l'environnement (voir Backend/rag-jo-orchestration/.env,
pas le .env de ce service — passer la clé explicitement à `docker exec -e`).

Usage (depuis /app dans le conteneur service-5-recherche) :
    python -m scripts.generer_grand_echantillon --n 200 --sortie eval/grand_echantillon_texte_normatif.json
"""

import argparse
import json
import os
import random
import time

import httpx
from qdrant_client import QdrantClient
from qdrant_client.models import Filter, FieldCondition, MatchValue, Range

from config import QDRANT_HOST, QDRANT_PORT, COLLECTION_QDRANT, LLM_MODELE

TAILLE_LOT_GENERATION = 8
NOMBRE_MOTS_MINIMUM = 15  # évite les chunks trop courts/boilerplate purs


def echantillonner_chunk_ids(client, n):
    """
    Récupère les chunk_id de tous les segments "texte normatif" avec assez
    de contenu, puis en tire n au hasard. Scroll léger (pas de payload
    complet, juste chunk_id) pour rester rapide sur ~64k points.
    """
    filtre = Filter(
        must=[
            FieldCondition(key="type_acte", match=MatchValue(value="texte normatif")),
            FieldCondition(key="nombre_mots", range=Range(gte=NOMBRE_MOTS_MINIMUM)),
        ]
    )

    tous_les_ids = []
    offset = None
    while True:
        points, offset = client.scroll(
            collection_name=COLLECTION_QDRANT,
            scroll_filter=filtre,
            limit=1000,
            offset=offset,
            with_payload=False,
            with_vectors=False,
        )
        tous_les_ids.extend(p.id for p in points)
        if offset is None:
            break

    print(f"{len(tous_les_ids)} chunks texte normatif éligibles (>= {NOMBRE_MOTS_MINIMUM} mots).")
    random.seed(42)  # reproductible : même échantillon si on relance
    return random.sample(tous_les_ids, min(n, len(tous_les_ids)))


def generer_questions_pour_lot(chunks, cle_api):
    """
    Appelle Groq une fois pour tout un lot de chunks : demande une question
    naturelle par chunk, renvoyées sous forme de liste JSON dans le même
    ordre que les chunks fournis (plus économe en tokens/appels qu'un appel
    par chunk).
    """
    extraits = []
    for i, chunk in enumerate(chunks, start=1):
        pl = chunk.payload
        extraits.append(
            f"EXTRAIT {i}\n"
            f"Document : {pl.get('titre_document', '')}\n"
            f"Section : {pl.get('titre_section', '')}\n"
            f"Texte : {pl.get('texte', '')}"
        )

    instructions = (
        "Pour chaque extrait numéroté ci-dessous, génère UNE question "
        "naturelle, telle qu'un utilisateur réel la taperait dans un "
        "chatbot de recherche juridique, et dont la réponse se trouve "
        "entièrement et UNIQUEMENT dans le texte de cet extrait précis "
        "(pas dans le titre du document seul, pas une question généraliste "
        "à laquelle plusieurs documents pourraient répondre).\n"
        "Varie les formulations (question directe, requête façon "
        "mots-clés, avec ou sans référence explicite au numéro de "
        "décret/arrêté...), comme le ferait un panel d'utilisateurs "
        "différents.\n"
        "Réponds UNIQUEMENT avec un tableau JSON de chaînes de caractères, "
        "une question par extrait, dans le même ordre, sans aucun autre "
        "texte ni explication. Exemple de format : "
        '["Quelle est la question 1 ?", "Quelle est la question 2 ?"]'
    )

    # Le quota Groq se reconstitue vite (quelques dizaines de secondes,
    # voir les logs Service 6 ailleurs dans ce projet), donc on attend et
    # on réessaie sur 429 plutôt que d'abandonner le lot — sans ça, à
    # partir d'une certaine taille d'échantillon, la majorité des lots
    # échouent silencieusement (constaté : 32/200 questions generées au
    # premier essai, tout le reste perdu en 429).
    NOMBRE_TENTATIVES_MAX = 6
    for tentative in range(1, NOMBRE_TENTATIVES_MAX + 1):
        reponse = httpx.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {cle_api}"},
            json={
                "model": LLM_MODELE,
                "messages": [
                    {"role": "system", "content": instructions},
                    {"role": "user", "content": "\n\n".join(extraits)},
                ],
                "temperature": 0.7,
            },
            timeout=60.0,
        )
        if reponse.status_code != 429:
            break

        attente = float(reponse.headers.get("retry-after", 10))
        print(f"    429, attente {attente:.0f}s (tentative {tentative}/{NOMBRE_TENTATIVES_MAX})...", flush=True)
        time.sleep(attente + 1)

    reponse.raise_for_status()
    # httpx devine parfois mal l'encodage de la réponse (pas de charset
    # explicite dans le header Content-Type de Groq) et produit du mojibake
    # sur les accents : on décode nous-mêmes les octets bruts en UTF-8
    # plutôt que de faire confiance à reponse.json()/.text.
    corps = json.loads(reponse.content.decode("utf-8"))
    contenu = corps["choices"][0]["message"]["content"]

    # Le modèle répond parfois avec un bloc ```json ... ``` malgré la
    # consigne : on nettoie avant de parser.
    contenu = contenu.strip()
    if contenu.startswith("```"):
        contenu = contenu.split("```")[1]
        if contenu.startswith("json"):
            contenu = contenu[4:]

    questions = json.loads(contenu)
    if len(questions) != len(chunks):
        raise ValueError(
            f"Groq a renvoyé {len(questions)} questions pour {len(chunks)} extraits."
        )
    return questions


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--n", type=int, default=200)
    parser.add_argument("--sortie", default="eval/grand_echantillon_texte_normatif.json")
    args = parser.parse_args()

    cle_api = os.getenv("GROQ_API_KEY")
    if not cle_api:
        raise SystemExit("GROQ_API_KEY absente de l'environnement.")

    client = QdrantClient(host=QDRANT_HOST, port=QDRANT_PORT)

    ids_echantillon = echantillonner_chunk_ids(client, args.n)
    print(f"{len(ids_echantillon)} chunks tirés au sort pour génération de questions.")

    resultats = []
    for i in range(0, len(ids_echantillon), TAILLE_LOT_GENERATION):
        lot_ids = ids_echantillon[i : i + TAILLE_LOT_GENERATION]
        chunks = client.retrieve(
            collection_name=COLLECTION_QDRANT, ids=lot_ids, with_payload=True
        )

        try:
            questions = generer_questions_pour_lot(chunks, cle_api)
        except Exception as e:
            print(f"  Lot {i}-{i+len(lot_ids)} : échec ({e}), lot ignoré.")
            continue

        for chunk, question in zip(chunks, questions):
            pl = chunk.payload
            resultats.append(
                {
                    "id": f"g{len(resultats) + 1:04d}",
                    "question": question,
                    "expected_chunk_id": pl.get("chunk_id"),
                    "expected_document_id": pl.get("document_id"),
                    "note": f"Généré automatiquement (Groq) — {pl.get('titre_document', '')[:80]}",
                }
            )

        print(f"  {len(resultats)}/{len(ids_echantillon)} questions générées...", flush=True)
        time.sleep(3)  # throttling proactif, en plus du retry réactif sur 429

    with open(args.sortie, "w", encoding="utf-8") as f:
        json.dump(resultats, f, ensure_ascii=False, indent=2)

    print(f"\n{len(resultats)} questions écrites dans {args.sortie}")


if __name__ == "__main__":
    main()
