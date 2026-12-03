# RAG Journal Officiel — déploiement autonome

Ce dossier contient le `docker-compose.yml` qui assemble et démarre
l'ensemble du pipeline RAG (Retrieval-Augmented Generation) du Journal
Officiel du Sénégal : la base vectorielle, les six services applicatifs,
l'orchestrateur d'ingestion, la gateway et le front. C'est le point de
départ pour lancer tout le projet en local ou sur un serveur.

## Architecture

Le projet a deux moitiés fonctionnelles, mais tous les services tournent
en permanence.

La première moitié remplit Qdrant. L'orchestrateur d'ingestion lit les
documents du Journal Officiel dans PostgreSQL par lots (Service 1), les
découpe en segments courts et cohérents (Service 2), calcule un vecteur
pour chaque segment (Service 3), puis écrit le tout dans Qdrant
(Service 4). Ces quatre services et l'orchestrateur tournent en continu,
prêts à répondre à tout moment à une ingestion déclenchée via
`POST /api/ingest` — typiquement appelée par le backend du site du
Journal Officiel à chaque nouvelle publication.

La seconde moitié répond aux questions des utilisateurs. Le front envoie
la question à la gateway, qui interroge d'abord le Service 5 pour
retrouver les segments les plus pertinents dans Qdrant, puis le Service 6
pour rédiger une réponse à partir de ces segments (en s'appuyant sur Groq
comme modèle de langage). La gateway sert aussi les PDF stockés dans MinIO,
pour que le front puisse afficher le document source d'une réponse.

## Déploiement

### 1) Démarrer le système

```bash
docker compose up -d --build
```

Cette commande démarre tous les services : Qdrant, les services 1 à 6,
l'orchestrateur d'ingestion, la gateway et le front.

### 2) Remplir Qdrant (ingestion)

À faire une première fois, puis à chaque fois qu'on veut ingérer de
nouveaux documents ou reconstruire l'index :

```bash
curl -X POST http://localhost:8000/api/ingest
```

La route répond immédiatement (l'ingestion continue en tâche de fond) ;
l'avancement se suit avec :

```bash
curl http://localhost:8000/api/ingest/status
```

Le checkpoint de l'orchestrateur (volume `orchestrateur_data`) garantit
que seuls les documents nouveaux depuis le dernier passage sont traités,
pas de retraitement complet à chaque appel. Le volume Qdrant étant
également persistant, les données restent après un redémarrage.

Pas d'authentification sur cette route pour l'instant (décision
explicite, à revoir si la gateway devient accessible plus largement que
le réseau interne).

### 3) Utiliser le chatbot

- Interface graphique : http://localhost:4200
- API directe : http://localhost:8000/api/chat

## Services

| Service | Rôle |
|---|---|
| `qdrant` | Base vectorielle : stocke les embeddings et métadonnées des segments |
| `service-1-consolidation` | Lit les documents depuis PostgreSQL |
| `service-2-segmentation` | Découpe les documents en segments/chunks |
| `service-3-vectorisation` | Calcule les embeddings des segments |
| `service-4-indexation` | Écrit les segments vectorisés dans Qdrant |
| `orchestrateur-ingestion` | Expose `POST /api/ingest` (via la gateway) et enchaîne les services 1 à 4 par lots |
| `service-5-recherche` | Recherche sémantique dans Qdrant à partir d'une question |
| `service-6-reponse` | Génère la réponse finale via Groq (ou en secours local) |
| `gateway` | Point d'entrée unique du front, relaie aussi `/api/ingest`, sert les PDF depuis MinIO |
| `frontend` | Interface Angular du chatbot |

## Variables d'environnement (fichier `.env`)

Ce dossier doit contenir un fichier `.env` (non versionné) avec les
variables suivantes :

```
DATABASE_URL=postgresql+psycopg2://<utilisateur>:<mot_de_passe>@<hôte>:5432/<base>
MINIO_ENDPOINT=<endpoint MinIO>
MINIO_ACCESS_KEY=<clé d'accès MinIO>
MINIO_SECRET_KEY=<clé secrète MinIO>
MINIO_SECURE=true
MINIO_BUCKET=<nom du bucket contenant les PDF>
GROQ_API_KEY=<clé API Groq>
```

`DATABASE_URL` pointe vers la base PostgreSQL source du Journal Officiel
(en dehors de ce déploiement, d'où l'usage de `host.docker.internal` pour
la joindre depuis les conteneurs). Les variables `MINIO_*` permettent à la
gateway de servir les PDF, et `GROQ_API_KEY` permet au Service 6 d'appeler
le modèle de langage.

## Notes de performance (ingestion)

- `TAILLE_LOT_SQL=50` (Service 1) : les documents sont renvoyés par petits
  lots. Un lot plus petit signifie moins de segments à vectoriser d'un
  coup, donc chaque appel `/api/vectorize` reste rapide, ce qui évite les
  timeouts HTTP et l'empilement de tentatives en arrière-plan côté
  Service 3 (le calcul d'une tentative précédente continue de tourner même
  après un timeout côté client, ce qui sature le CPU si plusieurs
  tentatives s'accumulent).
- `TIMEOUT_HTTP=1800` (orchestrateur) : filet de sécurité pour laisser le
  temps à un gros lot de se vectoriser sur CPU sans faire échouer l'appel
  HTTP prématurément.

## Volumes

- `qdrant_data` : contenu de la base vectorielle, persistant entre les
  redémarrages.
- `orchestrateur_data` : fichier de checkpoint de l'ingestion
  (`data/ingestion_checkpoint.json`), pour reprendre une ingestion
  interrompue sans tout relire depuis le début.
