# Service 5 recherche

Ce service fait la recherche de segments pertinents dans Qdrant pour le projet RAG Journal Officiel du Sénégal.

Il reçoit une question utilisateur, la transforme en embedding, interroge Qdrant, récupère les segments les plus proches et renvoie les textes avec leurs sources au Service 6.

---

## Rôle dans le pipeline

1. Service 1 : consolidation / ingestion depuis PostgreSQL
2. Service 2 : segmentation des documents
3. Service 3 : vectorisation des segments
4. Service 4 : indexation des segments dans Qdrant
5. **Service 5 : recherche des segments pertinents**
6. Service 6 : génération de la réponse avec le LLM

---

## Fonctionnement

Le Service 5 :

- reçoit une question via l’API ;
- transforme la question en vecteur avec un modèle d’embedding ;
- interroge la collection Qdrant ;
- applique les filtres éventuels ;
- combine recherche vectorielle et recherche par mots-clés ;
- garde les résultats ayant un score suffisant ;
- renvoie les meilleurs segments au Service 6.

---

## Évaluer la qualité du retrieval

Le dossier `eval/` contient deux jeux de questions et trois scripts pour
mesurer la qualité de la recherche (hit@k, MRR, comportements
d'abstention), à rejouer après tout changement touchant le chunking,
l'embedding, le scoring ou un futur reranker.

Les questions sont réparties en deux fichiers, tenus à jour manuellement
(règle exacte dans `CLAUDE.md` à la racine du repo) :
- `questions_qui_marchent.json` — suite de non-régression, à faire passer
  à chaque changement ;
- `questions_qui_ne_marchent_pas.json` — cas connus pour échouer
  aujourd'hui, gardés pour suivre leur statut. Dès qu'une question y passe
  au vert, elle est déplacée dans `questions_qui_marchent.json` (le rejeu
  de toute la suite pour vérifier l'absence de régression n'est plus
  systématique depuis le 2026-07-29, voir `CLAUDE.md`).

Les deux fichiers regroupent depuis le 2026-07-29 l'ancien lot manuel ET
l'ancien grand échantillon (`grand_echantillon_qui_marchent.json` /
`grand_echantillon_qui_ne_marchent_pas.json`, fusionnés puis supprimés). Les
questions dont l'échec vient d'un problème de qualité des données
(extraction PDF, hors de notre contrôle) plutôt que d'un bug de retrieval
sont à part dans `questions_souci_extraction.json`, pas rejouées par ces
scripts.

Les scripts appellent `RechercheDocument` directement en mémoire (pas
d'appel HTTP) : le port du Service 5 n'est pas publié côté host, seuls
Qdrant (`:6333`) et la gateway (`:8000`) le sont.

⚠️ **Ces scripts ne tournent qu'à l'intérieur du conteneur Docker**
`jo_service_5_recherche`, jamais avec un Python local : leurs dépendances
(`qdrant_client`, le modèle d'embedding...) ne sont installées que dans
l'image du service, pas sur la machine hôte. Les lancer directement avec un
Python local échouera avec des `ModuleNotFoundError` (`app`,
`qdrant_client`...).

**1) Copier le dossier eval dans le conteneur** — commande à exécuter
**depuis la racine du repo** (`c:\Projet\chatbot_jo`), pas depuis
`Backend/service-5-recherche` (sinon le chemin source ne correspond à
rien). Le `/.` final est important : sans lui, si `/app/eval` existe déjà
dans le conteneur, la copie s'imbrique dans un sous-dossier au lieu
d'écraser les fichiers :

```bash
docker cp Backend/service-5-recherche/eval/. jo_service_5_recherche:/app/eval
```

**2) Lancer l'évaluation hit@k / MRR** (mesure le rang du bon chunk/document
dans les résultats, un script par jeu de questions) :

```bash
docker exec -w /app jo_service_5_recherche python -m eval.run_eval_qui_marchent
docker exec -w /app jo_service_5_recherche python -m eval.run_eval_qui_ne_marchent_pas
```

**3) Lancer les cas limites** (questions sans bonne réponse dans le
corpus, ou références invalides : vérifie que le service s'abstient bien
plutôt que de répondre hors sujet) :

```bash
docker exec -w /app jo_service_5_recherche python -m eval.run_cas_limites
```

Sous Git Bash sur Windows, préfixer les commandes `docker exec -w /app ...`
par `MSYS_NO_PATHCONV=1` pour éviter que `-w /app` ne soit transformé en
chemin Windows.

Chaque script `run_eval_*` écrit aussi un rapport détaillé horodaté
(`eval/rapport_<jeu>_<date>.json`) dans le conteneur, en plus du résumé
affiché dans la console.

---

