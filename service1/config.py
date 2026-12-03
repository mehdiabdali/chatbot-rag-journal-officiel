"""
Configuration du Service 1 (consolidation).

Tout est lu depuis des variables d'environnement (avec une valeur par défaut
quand ça a du sens). Comme ça, on ne touche plus au code pour changer un
paramètre : on change juste le fichier .env ou les variables passées par
Docker.

Remarque : seuls DATABASE_URL et TAILLE_LOT_SQL sont utilisés par ce
service. Les autres réglages (Qdrant, embeddings, LLM, recherche) concernent
les Services 3, 4, 5 et 6 — chacun a sa propre copie de ce fichier avec ses
propres constantes.
"""

import os
from dotenv import load_dotenv

load_dotenv()


def _lire(nom, valeur_defaut):
    """Lit une variable d'environnement, sinon renvoie la valeur par défaut."""
    valeur = os.getenv(nom)
    if valeur is None or valeur.strip() == "":
        return valeur_defaut
    return valeur


def _lire_entier(nom, valeur_defaut):
    try:
        return int(_lire(nom, str(valeur_defaut)))
    except ValueError:
        return valeur_defaut


# ===================== Base SQL source (Journal Officiel) =====================
# URL de connexion au format SQLAlchemy. Exemples :
#   PostgreSQL : postgresql+psycopg2://user:motdepasse@localhost:5432/journal_officiel
#   MySQL      : mysql+pymysql://user:motdepasse@localhost:3306/journal_officiel
#   SQLite     : sqlite:///chemin/vers/base.db
#
# Volontairement PAS de valeur par défaut : le fichier de checkpoint de
# l'ingestion (voir orchestrateur-ingestion) ne retient qu'un "dernier_id"
# sans savoir de quelle base il vient. Un run lancé par erreur sans
# DATABASE_URL positionnée retomberait silencieusement sur une base de démo
# locale sans rapport avec la vraie base ; le checkpoint avancerait quand
# même, et une ingestion ultérieure contre la vraie base reprendrait "où
# elle s'était arrêtée" en sautant silencieusement le début de la vraie
# plage d'id. C'est exactement ce qui s'est produit une fois (~1650
# documents jamais ingérés) : mieux vaut un démarrage en échec immédiat et
# explicite qu'un trou d'ingestion invisible.
DATABASE_URL = os.getenv("DATABASE_URL")
if not DATABASE_URL or not DATABASE_URL.strip():
    raise RuntimeError(
        "DATABASE_URL n'est pas définie. Ce service ne doit jamais démarrer "
        "avec une base de données implicite : positionne DATABASE_URL "
        "explicitement (fichier .env ou variable d'environnement Docker)."
    )

# Nombre de lignes lues par lot dans la base SQL.
TAILLE_LOT_SQL = _lire_entier("TAILLE_LOT_SQL", 500)
