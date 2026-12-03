"""
API HTTP de l'orchestrateur d'ingestion.

Expose une route pour déclencher l'ingestion à la demande : le backend du
site du Journal Officiel appelle cette route à chaque nouvelle publication,
au lieu qu'un humain relance manuellement le script `main_ingestion_sql.py`.
Le script CLI reste disponible pour un lancement manuel ponctuel (voir
README), mais ce fichier est le point d'entrée normal du conteneur.

Comme l'ingestion peut prendre plusieurs minutes, la route ne bloque pas :
elle lance le travail dans un thread et répond tout de suite. L'état
(en cours / succès / échec) reste consultable via /api/ingest/status, pour
diagnostiquer un problème sans avoir à aller lire les logs du conteneur.
"""

import logging
import os
import threading
from datetime import datetime, timezone

from fastapi import FastAPI, HTTPException

from orchestrateur import OrchestrateurIngestion


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)

app = FastAPI(
    title="Orchestrateur d'ingestion",
    description="Déclenche à la demande le pipeline d'ingestion (Service 1 -> 4).",
    version="1.0.0",
)

urls = {
    "consolidation": os.getenv("URL_SERVICE_1", "http://service-1-consolidation:8001"),
    "segmentation":  os.getenv("URL_SERVICE_2", "http://service-2-segmentation:8002"),
    "vectorisation": os.getenv("URL_SERVICE_3", "http://service-3-vectorisation:8003"),
    "indexation":    os.getenv("URL_SERVICE_4", "http://service-4-indexation:8004"),
}

orchestrateur = OrchestrateurIngestion(
    urls=urls,
    chemin_checkpoint=os.getenv("CHEMIN_CHECKPOINT", "data/ingestion_checkpoint.json"),
    timeout=float(os.getenv("TIMEOUT_HTTP", "1800")),
)

# Empêche deux ingestions de tourner en même temps (par exemple deux appels
# rapprochés du backend du site JO) : elles liraient/écriraient le même
# fichier de checkpoint et pourraient se marcher dessus.
_verrou = threading.Lock()

etat = {
    "statut": "jamais_lancee",  # jamais_lancee | en_cours | succes | echec
    "demarree_le": None,
    "terminee_le": None,
    "resultat": None,
    "erreur": None,
}


def _lancer_ingestion():
    """
    Exécute l'ingestion complète dans ce thread et met à jour `etat`.

    Toute exception est capturée ici : une ingestion en échec doit rester
    visible et consultable via /api/ingest/status, pas faire planter le
    processus du service (qui ne pourrait alors plus jamais réessayer).
    """
    etat["statut"] = "en_cours"
    etat["demarree_le"] = datetime.now(timezone.utc).isoformat()
    etat["terminee_le"] = None
    etat["erreur"] = None
    try:
        logger.info("Ingestion déclenchée via /api/ingest.")
        resultat = orchestrateur.ingerer_tout()
        etat["resultat"] = resultat
        etat["statut"] = "succes"
    except Exception as erreur:
        logger.exception("Échec de l'ingestion déclenchée via /api/ingest.")
        etat["statut"] = "echec"
        etat["erreur"] = str(erreur)
    finally:
        etat["terminee_le"] = datetime.now(timezone.utc).isoformat()
        _verrou.release()


@app.get("/")
def accueil():
    return {"service": "orchestrateur-ingestion", "status": "ok"}


@app.get("/health")
def health():
    return {"status": "ok", "service": "orchestrateur-ingestion"}


@app.post("/api/ingest")
def declencher_ingestion():
    """
    Déclenche une ingestion en tâche de fond et répond immédiatement.

    Si une ingestion est déjà en cours, ne relance rien plutôt que de
    superposer deux runs sur le même checkpoint : le second appel se
    contente de signaler l'état courant.
    """
    if not _verrou.acquire(blocking=False):
        return {
            "declenchee": False,
            "raison": "une ingestion est déjà en cours",
            "etat": etat,
        }

    # _verrou n'est libéré que dans le finally de _lancer_ingestion, qui
    # tourne dans le thread créé ci-dessous : si thread.start() lève une
    # exception AVANT que ce thread n'ait pu démarrer (ex. "can't start new
    # thread" en cas d'épuisement des ressources), _lancer_ingestion ne
    # s'exécute jamais et le verrou restait auparavant bloqué indéfiniment
    # — toute ingestion future refusée jusqu'au redémarrage du conteneur.
    try:
        thread = threading.Thread(target=_lancer_ingestion, daemon=True)
        thread.start()
    except Exception as erreur:
        _verrou.release()
        raise HTTPException(
            status_code=503,
            detail=f"Impossible de démarrer l'ingestion : {erreur}",
        )

    return {"declenchee": True, "etat": etat}


@app.get("/api/ingest/status")
def statut_ingestion():
    """Renvoie l'état de la dernière ingestion déclenchée via /api/ingest."""
    return etat
