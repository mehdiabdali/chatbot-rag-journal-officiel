"""
Configuration centralisÃ©e de la gateway.

Ce fichier contient uniquement les variables d'environnement et les
constantes partagÃ©es. Il ne contient aucune route FastAPI.
"""

import os

from dotenv import load_dotenv


load_dotenv()


def _lire_booleen(nom, valeur_defaut=False):
    """Lit une variable d'environnement boolÃ©enne."""
    valeur = os.getenv(nom)

    if valeur is None:
        return valeur_defaut

    return valeur.strip().lower() in {
        "1",
        "true",
        "yes",
        "oui",
        "on",
    }


def _lire_origines_cors():
    """
    Lit les origines CORS depuis CORS_ORIGINS.

    Format attendu :
        CORS_ORIGINS=http://localhost:4200,http://localhost:5500
    """
    valeur = os.getenv("CORS_ORIGINS")

    if not valeur:
        return [
            "http://localhost:4200",
            "http://localhost",
            "http://localhost:5500",
        ]

    return [
        origine.strip()
        for origine in valeur.split(",")
        if origine.strip()
    ]


URL_SERVICE_RECHERCHE = os.getenv(
    "URL_SERVICE_RECHERCHE",
    "http://service-5-recherche:8005",
)

URL_SERVICE_REPONSE = os.getenv(
    "URL_SERVICE_REPONSE",
    "http://service-6-reponse:8006",
)

URL_ORCHESTRATEUR = os.getenv(
    "URL_ORCHESTRATEUR",
    "http://orchestrateur-ingestion:8010",
)

TIMEOUT_SERVICES = float(
    os.getenv("TIMEOUT_SERVICES", "60")
)

CORS_ORIGINS = _lire_origines_cors()

MESSAGE_QUESTION_TROP_VAGUE = (
    "Votre question est trop vague. "
    "Veuillez prÃ©ciser le document, son numÃ©ro, sa date ou le sujet recherchÃ©."
)

MINIO_ENDPOINT = os.getenv("MINIO_ENDPOINT")
MINIO_ACCESS_KEY = os.getenv("MINIO_ACCESS_KEY")
MINIO_SECRET_KEY = os.getenv("MINIO_SECRET_KEY")
MINIO_SECURE = _lire_booleen(
    "MINIO_SECURE",
    valeur_defaut=True,
)
MINIO_VERIFY_TLS = _lire_booleen(
    "MINIO_VERIFY_TLS",
    valeur_defaut=False,
)
MINIO_BUCKET = os.getenv(
    "MINIO_BUCKET",
    "jors-reprise",
)

