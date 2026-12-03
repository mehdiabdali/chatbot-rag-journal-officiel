"""
Point d'entrée de l'ingestion en ligne de commande (lancement manuel ponctuel).

Le conteneur orchestrateur-ingestion tourne normalement comme un service HTTP
permanent (voir service_http.py, route POST /api/ingest) : c'est la voie
normale, utilisée par le backend du site du Journal Officiel. Ce script reste
disponible pour un lancement manuel ponctuel, par exemple :
    docker compose exec jo_orchestrateur python main_ingestion_sql.py

Ne pas lancer ce script en même temps qu'une ingestion déclenchée via
/api/ingest : les deux partageraient le même fichier de checkpoint sans se
coordonner, ce qui peut le corrompre.

Les adresses des services sont lues dans les variables d'environnement, avec des valeurs par défaut adaptées au docker-compose.
"""

import logging
import os

from orchestrateur import OrchestrateurIngestion


def configurer_logs():
    """
    Met en place l'affichage des journaux dans la console.

    Le format choisi affiche l'heure, le niveau de gravité (INFO, WARNING,
    ERROR...) et le message, ce qui permet de suivre facilement le
    déroulement de l'ingestion dans les journaux du conteneur Docker.
    """
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )


def main():
    """
    Point d'entrée du programme.

    Construit les adresses des quatre services d'ingestion à partir des
    variables d'environnement (avec des valeurs par défaut qui correspondent
    aux noms de service définis dans le docker-compose), puis crée
    l'orchestrateur et lui demande d'ingérer toutes les sources disponibles.
    """
    configurer_logs()

    # Adresses des quatre services appelés successivement pour chaque lot de
    # documents : consolidation (lecture SQL), segmentation, vectorisation,
    # puis indexation dans Qdrant.
    urls = {
        "consolidation": os.getenv("URL_SERVICE_1", "http://service-1-consolidation:8001"),
        "segmentation":  os.getenv("URL_SERVICE_2", "http://service-2-segmentation:8002"),
        "vectorisation": os.getenv("URL_SERVICE_3", "http://service-3-vectorisation:8003"),
        "indexation":    os.getenv("URL_SERVICE_4", "http://service-4-indexation:8004"),
    }

    orchestrateur = OrchestrateurIngestion(
        urls=urls,
        # Le fichier de checkpoint mémorise, pour chaque source, l'identifiant
        # SQL du dernier document déjà traité. Il permet de reprendre
        # l'ingestion là où elle s'était arrêtée plutôt que de tout refaire
        # depuis le début en cas d'interruption.
        chemin_checkpoint=os.getenv("CHEMIN_CHECKPOINT", "data/ingestion_checkpoint.json"),
        # Timeout HTTP volontairement élevé (30 minutes par défaut) : la
        # vectorisation d'un gros lot de segments sur CPU peut prendre
        # plusieurs minutes, et un timeout trop court ferait échouer des
        # appels qui étaient simplement en train de terminer leur calcul.
        timeout=float(os.getenv("TIMEOUT_HTTP", "1800")),
    )
    orchestrateur.ingerer_tout()


if __name__ == "__main__":
    main()
