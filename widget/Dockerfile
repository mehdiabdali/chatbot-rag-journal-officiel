# Widget statique (HTML/CSS/JS + pdfjs) : pas de build, juste servi par nginx.
# Fichiers copiés un par un (plutôt que "COPY . ") pour ne pas exposer
# nginx.conf, Dockerfile, .git ou README.md comme fichiers statiques servis.
FROM nginx:alpine
COPY widget.css widget.js /usr/share/nginx/html/
COPY pdfjs/ /usr/share/nginx/html/pdfjs/
COPY nginx.conf /etc/nginx/conf.d/default.conf
# index.html.template : data-api-base y est un placeholder ${WIDGET_API_BASE}.
# L'image nginx:alpine exécute déjà, à chaque démarrage de conteneur, le
# script docker-entrypoint.d/20-envsubst-on-templates.sh qui fait un envsubst
# de tout fichier *.template trouvé dans NGINX_ENVSUBST_TEMPLATE_DIR vers
# NGINX_ENVSUBST_OUTPUT_DIR (mécanisme prévu à l'origine pour les .conf, mais
# générique). On le détourne ici pour écrire index.html directement dans le
# dossier servi par nginx, recalculé à chaque "docker compose up" à partir de
# la vraie variable d'env — pas besoin de rebuild l'image pour changer d'URL.
COPY index.html.template /etc/nginx/templates/index.html.template
ENV NGINX_ENVSUBST_OUTPUT_DIR=/usr/share/nginx/html
# Valeur de repli si WIDGET_API_BASE n'est pas fournie par docker-compose,
# pour que le comportement par défaut reste identique à avant ce correctif.
ENV WIDGET_API_BASE=http://localhost:8000
EXPOSE 80
