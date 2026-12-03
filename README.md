# Chatbot RAG du Journal Officiel du Sénégal

Assistant conversationnel qui répond à des questions juridiques à partir des textes publiés au Journal Officiel du Sénégal. On pose sa question en langage courant, le système retrouve les passages pertinents parmi les textes normatifs et les annonces, puis rédige une réponse qui cite ses sources, avec un accès direct au PDF d'origine.

Le projet a été conçu et développé à trois pendant un stage d'été en 2026, à Dakar. Il s'agit d'un pipeline RAG (*Retrieval-Augmented Generation*) découpé en microservices, chacun dans son propre conteneur Docker.

## Architecture

Le système comporte deux chaînes qui tournent en permanence.

**L'ingestion** alimente la base vectorielle. L'orchestrateur lit les documents par lots dans PostgreSQL, les découpe en segments (article par article quand c'est possible), calcule un vecteur pour chaque segment, puis les indexe dans Qdrant avec leurs métadonnées. Un checkpoint permet de ne traiter que les nouveaux documents à chaque passage, ce qui permet de déclencher l'ingestion à chaque nouvelle parution.

**Les réponses** passent par la gateway, seul point d'entrée des interfaces. Le service 6 analyse la question et lance la recherche du service 5, qui combine recherche sémantique et recherche par mots-clés (BM25), fusionnées par RRF. Le service 6 vérifie ensuite que les extraits trouvés répondent vraiment à la question, relance une recherche si ce n'est pas le cas, puis rédige la réponse avec un modèle de langage. La gateway sert aussi les PDF stockés dans MinIO pour afficher le document source.

```text
INGESTION (pilotée par orchestrateur-ingestion)

  PostgreSQL
      |
  Service 1   consolidation
      |
  Service 2   segmentation
      |
  Service 3   vectorisation
      |
  Service 4   indexation  ------>  Qdrant
                                     ^
QUESTIONS                            |
                                     |
  Widget / Front                     |
      |                              |
  Gateway  ---> MinIO (PDF)          |
      |                              |
  Service 6   réponse                |
      |                              |
  Service 5   recherche  ------------+
```

## Contenu du dépôt

| Dossier | Rôle |
|---|---|
| `rag-jo-orchestration/` | `docker-compose.yml` qui assemble et démarre l'ensemble du système |
| `orchestrateur-ingestion/` | Enchaîne les services 1 à 4 par lots, exposé via `POST /api/ingest` |
| `service1/` | Consolidation : lecture et normalisation des documents depuis PostgreSQL |
| `service2/` | Segmentation des documents en passages cohérents |
| `service3/` | Vectorisation avec sentence-camembert, plus un vecteur BM25 pour la recherche hybride |
| `service4/` | Indexation des segments et de leurs métadonnées dans Qdrant |
| `service5/` | Recherche hybride dans Qdrant, avec les jeux d'évaluation dans `eval/` |
| `service6/` | Agent de recherche (LangChain) et génération de la réponse |
| `gateway/` | API d'entrée : `/api/chat`, relais de l'ingestion, accès aux PDF dans MinIO |
| `frontend/` | Interface web en Angular avec visionneuse PDF intégrée |
| `widget/` | Bulle de chat en JavaScript sans framework, intégrable sur n'importe quel site |

Chaque dossier a son propre README, qui détaille le fonctionnement du service, ses routes et sa configuration.

## Stack technique

- **Back-end** : Python, FastAPI, Docker Compose
- **Recherche** : Qdrant, embeddings `dangvantuan/sentence-camembert-base`, recherche hybride dense + BM25
- **Génération** : LangChain et Groq (`llama-3.3-70b-versatile` pour la réponse, `llama-3.1-8b-instant` pour les décisions de l'agent)
- **Données** : PostgreSQL pour les textes, MinIO pour les PDF
- **Interfaces** : Angular, JavaScript, PDF.js

## Évaluation

La qualité de la recherche est mesurée sur un jeu de questions construites à partir de textes réels du Journal Officiel, tirés au hasard dans le corpus. Pour chaque question, on connaît le document et le passage qui contiennent la réponse, et on regarde à quel rang le système les retrouve. Résultats du dernier rapport (août 2026, 392 questions) :

| | Top 1 | Top 3 | Top 5 | Top 10 |
|---|---|---|---|---|
| Bon document | 96,2 % | 97,4 % | 97,4 % | 97,4 % |
| Bon passage | 59,9 % | 74,7 % | 79,8 % | 86,5 % |

Les questions dont l'échec vient d'un problème d'extraction du PDF source, et non de la recherche elle-même, sont suivies à part et ne sont pas comptées dans ces chiffres.

Un second jeu de cas limites vérifie que le système préfère s'abstenir plutôt qu'inventer une réponse quand le corpus ne contient pas l'information. Les scripts, les questions et les rapports se trouvent dans `service5/eval/`.

## Lancer le projet

Le système s'appuie sur deux sources de données qui ne sont pas fournies ici : une base PostgreSQL contenant les textes du Journal Officiel et un bucket MinIO contenant les PDF.

1. Dans `rag-jo-orchestration/`, copier `.env.example` en `.env` et le compléter (connexion PostgreSQL, accès MinIO, clé Groq, URL publique de la gateway). Sans clé Groq, le service 6 bascule sur une réponse extraite des documents, sans modèle de langage.

2. Démarrer l'ensemble des services :

```bash
cd rag-jo-orchestration
docker compose up -d --build
```

3. Lancer une première ingestion, puis suivre son avancement :

```bash
curl -X POST http://localhost:8000/api/ingest
curl http://localhost:8000/api/ingest/status
```

4. Poser des questions depuis le widget sur http://localhost:4200, ou directement sur l'API avec `POST http://localhost:8000/api/chat`.

L'interface Angular se lance séparément depuis `frontend/` avec `npm install` puis `npm start`. Elle utilise elle aussi le port 4200 : il faut arrêter le conteneur du widget avant de la démarrer.
