"""
Configuration centrale du projet RAG Journal Officiel.

Rôle du fichier :
- lire les paramètres depuis les variables d'environnement ;
- fournir des valeurs par défaut si les variables ne sont pas définies ;
- éviter d'écrire les paramètres directement en dur dans le code ;
- permettre de changer la configuration avec un fichier .env ou Docker.

TDans le Service 4, les paramètres les plus importants sont ceux de Qdrant :
- COLLECTION_QDRANT ;
- QDRANT_HOST ;
- QDRANT_PORT ;
- TAILLE_LOT_UPSERT.

Le Service 4 utilise ces variables pour :
- se connecter à Qdrant ;
- savoir dans quelle collection stocker les segments ;
- envoyer les points par lots.

"""

import os
from dotenv import load_dotenv

#charge automatiquement les varaibles definies dans un fichier .env
load_dotenv()


def _lire(nom, valeur_defaut):
    """Lit une variable d'environnement, sinon renvoie la valeur par défaut."""
    valeur = os.getenv(nom)
    if valeur is None or valeur.strip() == "":
        return valeur_defaut
    return valeur


def _lire_entier(nom, valeur_defaut):
    """
    lit une variable d'nevironnement et la convertit en entier 

    sinon on garde la valeur par default
    """
    try:
        return int(_lire(nom, str(valeur_defaut)))
    except ValueError:
        return valeur_defaut


def _lire_flottant(nom, valeur_defaut):
    try:
        return float(_lire(nom, str(valeur_defaut)))
    except ValueError:
        return valeur_defaut


# ===================== Modèle d'embedding =====================
# IMPORTANT : le Service 3 (vectorisation) et le Service 5 (recherche)
# doivent utiliser EXACTEMENT le même modèle.
MODELE_EMBEDDING = _lire("MODELE_EMBEDDING", "dangvantuan/sentence-camembert-base")

# Taille de lot pour l'encodage. Plus c'est grand, plus c'est rapide,
# mais plus ça consomme de mémoire (RAM ou VRAM si GPU).
TAILLE_LOT_EMBEDDING = _lire_entier("TAILLE_LOT_EMBEDDING", 64)


# ===================== Qdrant (base vectorielle) =====================
# On passe en mode SERVEUR (un conteneur Qdrant dédié).
# Fini le mode fichier local qui verrouille le dossier et empêche
# l'ingestion et l'API de tourner en même temps.
COLLECTION_QDRANT = _lire("COLLECTION_QDRANT", "jo_segments")
QDRANT_HOST = _lire("QDRANT_HOST", "localhost")
QDRANT_PORT = _lire_entier("QDRANT_PORT", 6333)

# Taille de lot pour l'envoi des points vers Qdrant.
TAILLE_LOT_UPSERT = _lire_entier("TAILLE_LOT_UPSERT", 256)

# Ancien chemin local — conservé seulement pour compatibilité / tests hors ligne.
CHEMIN_QDRANT = _lire("CHEMIN_QDRANT", "qdrant_data")


# ===================== Base SQL source (Journal Officiel) =====================
# URL de connexion au format SQLAlchemy. Exemples :
#   PostgreSQL : postgresql+psycopg2://user:motdepasse@localhost:5432/journal_officiel
#   MySQL      : mysql+pymysql://user:motdepasse@localhost:3306/journal_officiel
#   SQLite     : sqlite:///chemin/vers/base.db
DATABASE_URL = _lire("DATABASE_URL", "sqlite:///jo_demo.db")

# Nombre de lignes lues par lot dans la base SQL.
TAILLE_LOT_SQL = _lire_entier("TAILLE_LOT_SQL", 500)

# Fichier qui mémorise où on s'est arrêté (pour reprendre une ingestion coupée).
CHEMIN_CHECKPOINT = _lire("CHEMIN_CHECKPOINT", "ingestion_checkpoint.json")


# ===================== LLM (Service 6) =====================
# Le Service 6 utilise Groq. On garde un seul nom de variable cohérent partout.
LLM_MODELE = _lire("LLM_MODELE", "llama-3.3-70b-versatile")
GROQ_API_KEY = _lire("GROQ_API_KEY", "")


# ===================== Recherche (Service 5) =====================
SCORE_MINIMUM = _lire_flottant("SCORE_MINIMUM", 0.20)
NOMBRE_CANDIDATS = _lire_entier("NOMBRE_CANDIDATS", 20)
NOMBRE_MAX_RESULTATS = _lire_entier("NOMBRE_MAX_RESULTATS", 5)


# ===================== Recherche hybride (expérimental, branche test) =====================
# Même flag/mêmes noms que Service 3 et Service 5 (voir leurs config.py) :
# quand actif, le Service 4 déclare le vecteur sparse à la création d'une
# collection et l'attache à chaque point construit (si le segment reçu de
# Service 3 en a un).
ACTIVER_RECHERCHE_HYBRIDE = _lire("ACTIVER_RECHERCHE_HYBRIDE", "false").lower() == "true"
NOM_VECTEUR_SPARSE = _lire("NOM_VECTEUR_SPARSE", "texte_sparse")
