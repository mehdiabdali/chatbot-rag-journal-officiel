# Widget chatbot — Journal Officiel

Bulle de chat flottante (bas droite) permettant de poser des questions au
RAG du Journal Officiel, embarquable sur n'importe quel site tiers en
ajoutant deux balises. Autonome : pas de framework, pas de dépendance
externe, tout le HTML est construit et injecté par `widget.js` lui-même.

## Contenu du dossier

- `widget.js` — toute la logique (construit son propre HTML, appelle la
  gateway, affiche les sources, ouvre les PDF).
- `widget.css` — style du widget, isolé du style de la page hôte. Couleurs
  centralisées en variables CSS (`--widget-*`) en tête de fichier, pour
  reskinner facilement.
- `pdfjs/` — visualiseur PDF (pdf.js), utilisé pour ouvrir les documents
  sources cités dans les réponses.
- `index.html` — page de démo locale, sert d'exemple d'intégration et de
  bac à sable pour tester le widget. Ne fait pas partie de ce qu'on
  déploie chez un site tiers (voir plus bas).

## Intégrer le widget sur un site

Deux balises, juste avant `</body>` :

```html
<link rel="stylesheet" href="https://<où-tu-héberges-le-widget>/widget.css">
<script
  src="https://<où-tu-héberges-le-widget>/widget.js"
  data-api-base="https://<url-de-la-gateway>">
</script>
```

C'est tout : le site hôte n'a rien d'autre à fournir. Au chargement,
`widget.js` construit lui-même la bulle et le panneau de chat et les
ajoute à la page.

### `data-api-base`

URL de la gateway RAG (voir `Backend/gateway/main.py`), **sans laquelle le
widget ne fonctionnera pas** une fois hébergé ailleurs qu'en local : sans
cet attribut, les appels partent vers `http://localhost:8000`, c'est-à-dire
le `localhost` du visiteur, pas ton serveur. À renseigner avec l'URL
publique réelle de la gateway (ex: `https://gateway.mondomaine.sn`).

### Où héberger `widget.js` / `widget.css` / `pdfjs/`

Ces trois éléments doivent être servis ensemble, depuis le même
emplacement (le chemin vers `pdfjs/` est résolu par `widget.js` en absolu,
relatif à sa propre URL — donc pas besoin qu'ils soient au même endroit
que la page hôte, juste entre eux). Le dossier `widget/` de ce repo est
prévu pour être dockerisé et servi tel quel par nginx (voir `Dockerfile`) ;
dans le docker-compose global (`Backend/rag-jo-orchestration`), ce
conteneur est exposé sur le port `4200`.

### Placement du `<script>`

Le script doit être posé **juste avant `</body>`** : au moment où il
s'exécute, il suppose que `document.body` existe déjà pour pouvoir y
injecter son HTML.

### CORS côté gateway

La gateway autorise déjà les appels cross-origin depuis n'importe quelle
origine (`allow_origins=["*"]` dans `Backend/gateway/main.py`), justement
pour permettre ce type d'intégration sur des domaines qu'on ne connaît pas
à l'avance. Rien à configurer de ce côté-là pour un nouveau site qui
embarque le widget.

## Tester en local

Ouvrir `index.html` via un petit serveur local (pas en `file://`, les
navigateurs bloquent le chargement d'un `<script src="...">` relatif
depuis un fichier local) :

```
python -m http.server 5500
```

puis `http://localhost:5500/index.html`. La gateway doit tourner sur
`http://localhost:8000` (valeur de `data-api-base` déjà renseignée dans
`index.html` pour ce cas précis).

## Personnaliser les couleurs

Tout se joue dans le bloc `:root { --widget-*: ... }` en tête de
`widget.css` (+ son pendant `@media (prefers-color-scheme: dark)` pour le
thème sombre) — un seul endroit à modifier pour adapter le widget aux
couleurs d'un site hôte.
