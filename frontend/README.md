# Frontend — Chatbot Journal Officiel

Interface Angular du chatbot RAG du Journal Officiel du Sénégal. C'est la
seule partie du projet avec laquelle
l'utilisateur interagit directement : il pose une question, reçoit une
réponse rédigée par le modèle de langage, et peut consulter le PDF source
cité en appui de la réponse.

## Fonctionnalités

- Envoi d'une question à la gateway (`POST /api/chat`) et affichage
  progressif de la réponse, façon machine à écrire.
- Bouton d'arrêt en cours de réponse : annule l'appel HTTP s'il est encore
  en attente, ou coupe l'effet machine à écrire s'il est en train de
  s'afficher.
- Auto-scroll intelligent : la conversation défile automatiquement vers le
  bas tant qu'on ne remonte pas manuellement dedans (molette, tactile).
- Affichage de la source PDF associée à chaque réponse, dans un panneau
  latéral, avec un lecteur PDF.js intégré (`ngx-extended-pdf-viewer`) qui
  saute automatiquement au passage cité.
- Mode sombre, avec mémorisation du choix d'un chargement à l'autre.

## Lancer en développement

Le front a besoin que la gateway tourne déjà pour que les questions
obtiennent une réponse (voir
[`rag-jo-orchestration`](../Backend/rag-jo-orchestration) pour démarrer
tout le pipeline). Une fois la gateway démarrée :

```bash
npm install
npm start
```

L'application est alors servie sur http://localhost:4200 avec rechargement
à chaud.

## Construire pour la production

```bash
npm run build
```

Les fichiers compilés sont générés dans `dist/ChatBot/browser`.

## Déploiement Docker

Le `Dockerfile` compile l'application Angular dans une première étape,
puis sert les fichiers statiques obtenus avec nginx dans une seconde
étape. La configuration nginx (`nginx.conf`) relaie aussi les requêtes
`/api/documents/` vers la gateway : le lecteur PDF a ainsi l'impression de
charger le document depuis la même origine que l'application, ce qui est
nécessaire pour que sa recherche interne (Ctrl+F) fonctionne correctement
dans le navigateur.

Dans le déploiement complet, ce service est démarré avec les autres
depuis [`rag-jo-orchestration`](../Backend/rag-jo-orchestration) :

```bash
docker compose up -d --build frontend
```

## Structure du projet

Le composant principal, `AppComponent` (`src/app/app.ts`, `app.html`,
`app.scss`), concentre toute la logique de l'interface : il n'y a qu'un
seul composant, pas d'arborescence de composants séparés. Les couleurs
sont définies en propriétés CSS personnalisées dans `app.scss`, ce qui
permet de basculer entre mode clair et mode sombre en ne changeant que la
classe posée sur l'hôte du composant.

## Adresses attendues

Le front appelle la gateway sur `http://127.0.0.1:8000` pour `/api/chat`,
et sur un chemin relatif `/api/documents/...` pour les PDF (relayé par
nginx, voir plus haut). Si la gateway tourne ailleurs, il faut adapter ces
adresses dans `src/app/app.ts`.
