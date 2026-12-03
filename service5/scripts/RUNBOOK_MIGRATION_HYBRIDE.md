# Ce document sera obsolete des qu'on recevra le serveur




# Runbook — Créer la collection Qdrant hybride (dense + sparse BM25)

Ce document explique comment reproduire, sur un autre environnement, la
migration qui transforme une collection Qdrant existante (recherche
vectorielle dense seule) en collection hybride (dense + sparse BM25 avec
pondération IDF réelle sur le corpus).

Script utilisé : `migrer_hybride.py`, dans ce même dossier.

---

## Ce que fait le script

En une seule passe, pour chaque point de la collection source :

1. Crée la collection cible (`<COLLECTION_QDRANT>_hybride`) si elle
   n'existe pas encore, avec :
   - le même vecteur dense que la source (même dimension) ;
   - un vecteur sparse nommé `texte_sparse`, modèle BM25 (`fastembed`,
     `Qdrant/bm25`), avec `Modifier.IDF` — la pondération IDF est donc
     recalculée sur les vraies statistiques de **ce** corpus, pas sur un
     corpus générique.
2. Parcourt tous les points de la collection source par lots de 256.
3. Copie le vecteur dense tel quel (aucun recalcul, aucun appel au modèle
   d'embedding).
4. Calcule le vecteur sparse à partir du même texte que celui utilisé pour
   l'embedding dense (`contexte_embedding` + `texte` du payload — voir
   `construire_texte_pour_sparse` dans le script).
5. Envoie chaque point (dense + sparse) dans la collection cible.

**La collection source n'est jamais modifiée.** La migration est donc
entièrement réversible : pour tout annuler, il suffit de supprimer la
collection cible.

---

## Prérequis

- Un Qdrant accessible, avec la collection source déjà peuplée (vecteurs
  dense + payload contenant au moins `texte`, idéalement
  `contexte_embedding`).
- L'image Docker de `service-5-recherche` buildée (ou buildable depuis ce
  dossier) — elle contient déjà la dépendance `fastembed`.

---

## Étapes

### 1. Builder l'image (si pas déjà fait)

Depuis `Backend/service-5-recherche` :

```bash
docker build -t service5-migration .
```

### 2. Test sur un petit échantillon

**Toujours commencer par `--limite`** avant une migration complète, pour
vérifier que la connexion Qdrant et les noms de collection sont corrects
sans attendre la fin d'une migration complète :

```bash
docker run --rm --network <reseau_docker_du_qdrant_cible> \
  -e QDRANT_HOST=<hote_qdrant> \
  -e QDRANT_PORT=6333 \
  -e COLLECTION_QDRANT=<nom_de_la_collection_source> \
  service5-migration python -m scripts.migrer_hybride --limite 20
```

Vérifier dans les logs :
- `Source : <collection> (N points, dense D dims)` — la collection source
  a bien été trouvée, avec le bon nombre de points.
- `Collection <collection>_hybride créée (dense D dims + sparse IDF).`
- `20/20 migrés...`
- `Migration terminée : 20 points dans <collection>_hybride.`

### 3. Migration complète

Une fois le test validé, relancer sans `--limite` :

```bash
docker run --rm --network <reseau_docker_du_qdrant_cible> \
  -e QDRANT_HOST=<hote_qdrant> \
  -e QDRANT_PORT=6333 \
  -e COLLECTION_QDRANT=<nom_de_la_collection_source> \
  service5-migration python -m scripts.migrer_hybride
```

Le temps d'exécution dépend du nombre de points (chargement du modèle BM25
une seule fois au démarrage, puis calcul sparse par lot de 256).

---

## ⚠️ Points d'attention

**`COLLECTION_QDRANT` doit pointer vers la collection SOURCE, jamais vers
une collection déjà migrée.** Le script refuse de continuer si la
collection source a déjà un vecteur sparse `texte_sparse` (message
explicite : *"a déjà un vecteur sparse ... c'est déjà une collection
migrée"*) — comportement voulu depuis le 2026-07-17, pour éviter de migrer
silencieusement une collection hybride vers elle-même
(`<collection>_hybride_hybride`).

**Ne pas compter sur la valeur par défaut de `COLLECTION_QDRANT`** (dans
`config.py`) : elle vaut `jo_segments_hybride` par défaut (pour matcher
notre prod), donc sans le `-e COLLECTION_QDRANT=...` explicite ci-dessus,
le script chercherait une collection qui n'existe probablement pas ailleurs
et échouerait proprement (`Collection source introuvable`) plutôt que de
migrer la mauvaise collection.

**Sous Git Bash sur Windows**, si le réseau ou un chemin contient des
caractères que MSYS réinterprète, préfixer la commande par
`MSYS_NO_PATHCONV=1`.

---

## Après la migration

La nouvelle collection existe, mais rien ne l'utilise encore. Pour que la
recherche s'en serve réellement, activer sur les services concernés :

```
ACTIVER_RECHERCHE_HYBRIDE=true
COLLECTION_QDRANT=<nom_de_la_collection_source>_hybride
```

- **`service-5-recherche`** : indispensable, c'est lui qui interroge Qdrant
  pour répondre aux questions.
- **`service-3-vectorisation`** et **`service-4-indexation`** : nécessaire
  seulement si de nouveaux documents doivent être ingérés après la
  migration — sinon les nouveaux points n'auraient pas de vecteur sparse et
  la recherche hybride échouerait dessus.

Vérifier ensuite avec quelques questions réelles (idéalement via le
harnais d'évaluation du service, voir `README.md` du service) qu'aucune
régression n'apparaît avant de considérer la bascule terminée.

---

## Tout annuler

Supprimer la collection cible (`<collection>_hybride`) dans Qdrant, et
remettre `ACTIVER_RECHERCHE_HYBRIDE=false` / `COLLECTION_QDRANT` sur
l'ancienne collection. La collection source n'ayant jamais été modifiée,
rien d'autre n'est à faire.
