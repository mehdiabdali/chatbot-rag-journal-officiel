# Gateway

Point d'entrée unique du pipeline RAG Journal Officiel. C'est le seul
service que le front (Angular) appelle directement : la gateway ne fait
aucun calcul de recherche ou de génération elle-même, elle se contente
d'orchestrer les appels vers les autres services et de servir les PDF
sources.

## Rôle

- reçoit une question du front sur `POST /api/chat` ;
- appelle le Service 5 (recherche) pour trouver les segments les plus
  pertinents dans Qdrant ;
- appelle le Service 6 (réponse) pour rédiger la réponse à partir de ces
  segments ;
- assemble la réponse finale et les sources citées, dans le format attendu
  par le front ;
- sert les fichiers PDF stockés dans MinIO, pour que le front puisse
  afficher le document source d'une réponse ;
- gère le CORS entre le front (port 4200) et elle-même (port 8000).

## Endpoints

| Méthode | Chemin | Description |
|---|---|---|
| GET | `/api/health` | Vérifie que la gateway répond. Ne vérifie pas l'état des services 5 et 6. |
| GET | `/api/documents/{chemin_objet:path}` | Sert un PDF depuis MinIO, en streaming, avec `Content-Disposition: inline` pour un affichage direct dans le navigateur. |
| POST | `/api/chat` | Point d'entrée principal : reçoit `{question, type_acte?, numero_jo?, service_emetteur?, type_document?}`, renvoie `{texte, sources}`. |

## Variables d'environnement

| Variable | Rôle | Valeur par défaut |
|---|---|---|
| `URL_SERVICE_RECHERCHE` | Adresse du Service 5 | `http://service-5-recherche:8005` |
| `URL_SERVICE_REPONSE` | Adresse du Service 6 | `http://service-6-reponse:8006` |
| `MINIO_ENDPOINT` | Adresse du serveur MinIO | — (obligatoire) |
| `MINIO_ACCESS_KEY` | Identifiant d'accès MinIO | — (obligatoire) |
| `MINIO_SECRET_KEY` | Clé secrète MinIO | — (obligatoire) |
| `MINIO_SECURE` | Utiliser HTTPS pour se connecter à MinIO | `true` |
| `MINIO_BUCKET` | Nom du bucket contenant les PDF du Journal Officiel | `jors-reprise` |

Ces variables sont lues depuis un fichier `.env` (voir `load_dotenv()` dans
`main.py`) ou depuis les variables d'environnement passées par Docker
Compose.

## Lancer le service seul

```bash
pip install -r requirements.txt
uvicorn main:application --reload --port 8000
```

Le service a alors besoin que `URL_SERVICE_RECHERCHE` et
`URL_SERVICE_REPONSE` pointent vers des instances déjà démarrées des
services 5 et 6, et que les variables MinIO soient renseignées, sinon
`/api/chat` et `/api/documents` échoueront.

## Lancer tout le pipeline

Ce service fait partie du déploiement complet décrit dans
[`rag-jo-orchestration`](../rag-jo-orchestration/docker-compose.yml), qui
démarre la gateway avec tous les autres services dans le bon ordre.
