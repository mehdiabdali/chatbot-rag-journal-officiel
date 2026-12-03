# Orchestrateur d'ingestion

Programme qui remplit la base vectorielle Qdrant à partir des documents du
Journal Officiel stockés dans PostgreSQL. Il ne contient aucune logique
métier lui-même : il enchaîne, par appels HTTP, les quatre services qui
font le vrai travail.

## Rôle

Pour chaque source de documents (texte normatif, puis annonce), l'orchestrateur
répète, par lots successifs, la séquence suivante jusqu'à épuisement de la
source :

1. **Service 1 (consolidation)** — récupère un lot de documents depuis
   PostgreSQL ;
2. **Service 2 (segmentation)** — découpe chaque document en segments
   courts et cohérents (par article de préférence) ;
3. **Service 3 (vectorisation)** — calcule l'embedding de chaque segment ;
4. **Service 4 (indexation)** — enregistre les segments vectorisés dans
   Qdrant.

Un document qui échoue à la segmentation est simplement ignoré (et
consigné dans `documents_ignores.json` à la fin), sans bloquer le reste du
lot. L'étape vectorisation + indexation est réessayée automatiquement en
cas d'échec transitoire (jusqu'à 3 tentatives).

## Reprise après interruption (checkpoint)

L'orchestrateur écrit, après chaque lot traité avec succès, l'identifiant
SQL du dernier document traité dans un fichier de checkpoint (par défaut
`data/ingestion_checkpoint.json`). Si le programme est relancé, il reprend
l'ingestion juste après ce dernier identifiant, au lieu de tout retraiter
depuis le début.

Dans le déploiement Docker (voir `rag-jo-orchestration`), ce fichier vit
dans un volume nommé pour survivre à la suppression du conteneur entre deux
lancements.

## Forcer une ré-ingestion complète (tous les documents, pas juste les nouveaux)

Le checkpoint sert à ne traiter que les documents *nouveaux* depuis le
dernier passage — c'est le comportement voulu pour l'usage normal
(`POST /api/ingest` déclenché à chaque nouvelle publication du Journal
Officiel). Ce n'est **pas** documenté ailleurs, mais utile quand le code
d'un des quatre services change de façon à vouloir retraiter les documents
déjà ingérés (ex. changement du texte envoyé à l'embedding, changement du
schéma du payload Qdrant) :

1. **Sauvegarder le checkpoint actuel**, pour pouvoir vérifier après coup
   qu'on retombe sur les mêmes totaux :
   ```bash
   docker cp jo_orchestrateur:/app/data/ingestion_checkpoint.json ./checkpoint_backup.json
   ```
2. **Le vider** — l'orchestrateur repart alors du premier document de
   chaque source :
   ```bash
   docker exec jo_orchestrateur sh -c "echo '{}' > /app/data/ingestion_checkpoint.json"
   ```
3. **Reconstruire les conteneurs des services dont le code a changé**
   (`docker compose up -d --build service-X ...` depuis `rag-jo-orchestration`)
   avant de déclencher l'ingestion, sinon l'orchestrateur retraite tout avec
   l'ancien code.
4. **Déclencher normalement** via `POST /api/ingest` (voir section
   Déploiement du README de `rag-jo-orchestration`) et suivre la
   progression avec `GET /api/ingest/status` et/ou en lisant directement le
   checkpoint qui remonte de zéro.

Comme Service 4 fait un upsert par `chunk_id` (même id Qdrant à chaque
passage), une ré-ingestion complète **écrase en place** les points
existants plutôt que d'en créer des doublons — pas besoin de vider la
collection Qdrant avant de relancer. Un snapshot Qdrant de la collection
avant de commencer (`client.create_snapshot(collection_name=...)`) permet
de revenir en arrière si le résultat ne convient pas.

## Variables d'environnement

| Variable | Rôle | Valeur par défaut |
|---|---|---|
| `URL_SERVICE_1` | Adresse du Service 1 (consolidation) | `http://service-1-consolidation:8001` |
| `URL_SERVICE_2` | Adresse du Service 2 (segmentation) | `http://service-2-segmentation:8002` |
| `URL_SERVICE_3` | Adresse du Service 3 (vectorisation) | `http://service-3-vectorisation:8003` |
| `URL_SERVICE_4` | Adresse du Service 4 (indexation) | `http://service-4-indexation:8004` |
| `CHEMIN_CHECKPOINT` | Chemin du fichier de checkpoint | `data/ingestion_checkpoint.json` |
| `TIMEOUT_HTTP` | Timeout (en secondes) des appels HTTP vers les services | `1800` |

Le timeout est volontairement élevé : la vectorisation d'un gros lot de
segments sur CPU peut prendre plusieurs minutes, et un timeout trop court
ferait échouer un appel qui était simplement en train de terminer son
calcul.

## Déclencher une ingestion (route HTTP)

Le conteneur tourne en service permanent (port interne `8010`,
`service_http.py`) et expose :

- `POST /api/ingest` — déclenche une ingestion en tâche de fond et répond
  immédiatement (ne bloque pas jusqu'à la fin, qui peut prendre plusieurs
  minutes). Si une ingestion est déjà en cours, l'appel ne relance rien et
  se contente de renvoyer l'état courant.
- `GET /api/ingest/status` — renvoie l'état de la dernière ingestion
  (`jamais_lancee` / `en_cours` / `succes` / `echec`), avec le résultat
  (documents/segments traités) ou le message d'erreur.

Ces routes sont relayées par la gateway du déploiement complet, donc en
pratique on les appelle via :

```bash
curl -X POST http://<gateway>:8000/api/ingest
curl http://<gateway>:8000/api/ingest/status
```

C'est cette route que le backend du site du Journal Officiel appelle à
chaque nouvelle publication. Pas d'authentification sur cette route pour
l'instant 

Les healthchecks des services 1 à 4 garantissent qu'au démarrage du
déploiement, l'orchestrateur n'est marqué "healthy" qu'une fois les quatre
services réellement prêts à répondre (et pas seulement démarrés).

## Lancement manuel ponctuel (CLI)

Pour un lancement manuel en ligne de commande plutôt que via la route
HTTP — par exemple en dehors du déploiement Docker complet :

```bash
pip install -r requirements.txt
python main_ingestion_sql.py
```

Il faut alors que les quatre services (1 à 4) tournent déjà et soient
joignables aux adresses indiquées par les variables `URL_SERVICE_*`. Ne
pas lancer ce script en même temps qu'une ingestion déclenchée via
`/api/ingest` : les deux partageraient le même fichier de checkpoint sans
se coordonner entre eux.
