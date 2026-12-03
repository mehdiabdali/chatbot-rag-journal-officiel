# Service 6 reponse

# Service 6 reponse

## Rôle du service

Le Service 6 est le service de génération de réponse LLM du projet RAG Journal Officiel du Sénégal.

Il reçoit une question utilisateur, récupère les segments pertinents auprès du Service 5, construit un contexte documentaire, interroge un modèle LLM, puis renvoie une réponse finale avec les sources utilisées.

## Place dans le pipeline

1. Service 1 : consolidation / ingestion depuis PostgreSQL
2. Service 2 : segmentation
3. Service 3 : vectorisation
4. Service 4 : indexation Qdrant
5. Service 5 : recherche / retrieval
6. Service 6 : génération de réponse LLM

Le Service 6 arrive après le Service 5.

## Fonctionnement

Le Service 6 :

- reçoit une question utilisateur ;
- utilise les résultats fournis dans la requête s'ils existent ;
- sinon délègue la recherche à l'agent de recherche (voir ci-dessous), qui
  appelle le Service 5 sur `/api/search` ;
- filtre les résultats selon le score minimum ;
- construit un contexte avec les meilleurs segments ;
- construit un prompt pour le LLM ;
- appelle Groq si une clé API est configurée ;
- génère une réponse locale si Groq n'est pas disponible ;
- renvoie la réponse avec les sources utiles.

## Agent de recherche (LangChain)

Depuis que la gateway ne pré-recherche plus elle-même auprès du Service 5
(elle envoie `resultats: null`), c'est le Service 6 qui déclenche la
recherche à chaque question — via `app/agent_recherche.py`. L'agent
raisonne en trois étapes successives, chacune détaillée dans l'en-tête du
fichier :

1. **Décomposition** (`ACTIVER_DECOMPOSITION`, **désactivée par défaut**) —
   si la question combine plusieurs sujets distincts, elle est découpée en
   1 à 2 sous-questions autonomes, chacune traitée séparément. Testée le
   2026-08-04 sur `MODELE_AGENT_RAPIDE` : elle a scindé à tort des
   questions mono-sujet (dont une coupée en plein milieu d'une même
   phrase), sans jamais aider sur les cas testés, en doublant le temps de
   recherche à chaque scission — voir le commentaire dans `config.py`. À
   réévaluer avec un modèle plus capable avant réactivation par défaut.
2. **Choix de l'outil** — pour chaque sous-question, le LLM choisit entre :
   - `recherche_standard` : le canal mots-clés de Service 5 porte sur la
     question elle-même ;
   - `recherche_avec_mots_cles` : le canal mots-clés porte sur des
     synonymes/mots-clés du domaine juridique/administratif fournis par le
     LLM, pour une question contenant un sigle, un numéro d'article ou un
     terme précis qu'une requête en langage courant risque de mal faire
     correspondre.

   Service 5 fait toujours une recherche hybride (dense + mots-clés,
   fusion RRF) : ces deux outils ne changent donc pas "sémantique vs
   hybride", seulement le texte utilisé pour le canal mots-clés.
3. **Auto-évaluation + retrieval itératif** (`ACTIVER_RETRIEVAL_ITERATIF`,
   activée par défaut — corrective RAG) — le LLM juge si les extraits
   trouvés répondent réellement à la sous-question, pas seulement s'ils
   dépassent le score minimum. Si non, une seule relance est tentée
   (mots-clés d'expansion si le premier essai n'en avait pas utilisé,
   sinon un `top_k` élargi).

Les résultats de toutes les sous-questions sont ensuite fusionnés (dédoublonnés par `chunk_id`, meilleur score gardé) avant d'être renvoyés au reste du pipeline — le format reste une simple liste de segments, rien d'autre ne change en aval.

Les filtres actifs (`numero_jo`, `type_acte`...), choisis explicitement par
l'utilisateur côté widget, sont toujours transmis au Service 5 tels quels,
pour chaque sous-question et quel que soit l'outil choisi : le LLM ne les
voit jamais et ne peut donc pas les modifier.

Les étapes 1 et 3 utilisent chacune leur(s) propre(s) appel(s) LLM ; pour
limiter la latence et le quota Groq, l'agent utilise `MODELE_AGENT_RAPIDE`
(un modèle léger, distinct de `LLM_MODELE` réservé à la génération finale)
pour toutes ses décisions internes.

Sans `GROQ_API_KEY` configurée, ou si un appel LLM échoue à une étape
donnée, cette étape retombe sur son comportement le plus simple (pas de
décomposition, pas de relance, ou en dernier recours une recherche
standard) — aucun appel bloquant, comme le reste du service.

## Entrée

Route principale :

```http
POST /api/chat