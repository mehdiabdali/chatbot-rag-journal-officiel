"""
Configuration centrale du projet.

Tout est lu depuis des variables d'environnement (avec une valeur par défaut).
-modele embedding 
-configuration Qdrant
-connexion SQL
-paramètres du LLM
-paramètres de recherche

Comme ça, on ne touche plus au code pour changer un paramètre :
on change juste le fichier .env ou les variables passées par Docker pour mettre les bon paramètres


Certains paramètres présents dans config.py, comme SCORE_MINIMUM, NOMBRE_CANDIDATS ou NOMBRE_MAX_RESULTATS, 
concernent plutôt le Service 5 de recherche. Ils ne sont pas utilisés directement par le Service 3. 
Ils ont été conservés dans une configuration globale partagée entre plusieurs services.

"""

import os
from dotenv import load_dotenv

#chargement automatique des variables definies dans le .env
load_dotenv()


def _lire(nom, valeur_defaut):
    """Lit une variable d'environnement
    sinon renvoie la valeur par défaut."""
    valeur = os.getenv(nom)
    if valeur is None or valeur.strip() == "":
        return valeur_defaut
    return valeur


def _lire_entier(nom, valeur_defaut):
    """
    Lit une variable d'environnement et la convertit en entier.
    Si la variable n'existe pas ou n'est pas un entier, renvoie la valeur par défaut
    """
    try:
        return int(_lire(nom, str(valeur_defaut)))
    except ValueError:
        return valeur_defaut


def _lire_flottant(nom, valeur_defaut):
    """
    Lit une variable d'environnement et la convertit en nombre flottant.

    Si la conversion échoue, la valeur par défaut est utilisée
    
    """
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
# c'est le nombre de texte vectorisé een meme temps
TAILLE_LOT_EMBEDDING = _lire_entier("TAILLE_LOT_EMBEDDING", 64)


# ===================== Qdrant (base vectorielle) =====================
# On passe en mode SERVEUR (un conteneur Qdrant dédié).
# Fini le mode fichier local qui verrouille le dossier et empêche
# l'ingestion et l'API de tourner en même temps.

#nom de la collection
COLLECTION_QDRANT = _lire("COLLECTION_QDRANT", "jo_segments")

#adresse du serveur Qdrant
QDRANT_HOST = _lire("QDRANT_HOST", "localhost")

#port du serveur Qdrant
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

#URL de connexion à la BDD
DATABASE_URL = _lire("DATABASE_URL", "sqlite:///jo_demo.db")

# Nombre de lignes lues par lot dans la base SQL.
TAILLE_LOT_SQL = _lire_entier("TAILLE_LOT_SQL", 500)

# Fichier qui mémorise où on s'est arrêté (pour reprendre une ingestion coupée)
CHEMIN_CHECKPOINT = _lire("CHEMIN_CHECKPOINT", "ingestion_checkpoint.json")


# ===================== LLM (Service 6) =====================
# Le Service 6 utilise Groq. On garde un seul nom de variable cohérent partout.
LLM_MODELE = _lire("LLM_MODELE", "llama-3.3-70b-versatile")

#clé API Groq 
GROQ_API_KEY = _lire("GROQ_API_KEY", "")


# ===================== Recherche (Service 5) =====================

SCORE_MINIMUM = _lire_flottant("SCORE_MINIMUM", 0.20)
NOMBRE_CANDIDATS = _lire_entier("NOMBRE_CANDIDATS", 20)
NOMBRE_MAX_RESULTATS = _lire_entier("NOMBRE_MAX_RESULTATS", 5)


# ===================== Recherche hybride (expérimental, branche test) =====================
# Vecteur sparse BM25 calculé en plus du vecteur dense, pour la recherche
# hybride dense+sparse côté Service 5 (voir sa config.py pour le contexte
# complet). Même flag/mêmes noms que Service 4 et Service 5 : les trois
# doivent rester synchronisés (calculé ici, attaché au point par Service 4,
# interrogé par Service 5).
ACTIVER_RECHERCHE_HYBRIDE = _lire("ACTIVER_RECHERCHE_HYBRIDE", "false").lower() == "true"
MODELE_SPARSE = _lire("MODELE_SPARSE", "Qdrant/bm25")
NOM_VECTEUR_SPARSE = _lire("NOM_VECTEUR_SPARSE", "texte_sparse")
