"""
Configuration centrale du projet.

Tout est lu depuis des variables d'environnement (avec une valeur par défaut).
Comme ça, on ne touche plus au code pour changer un paramètre :
on change juste le fichier .env ou les variables passées par Docker.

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

# Nombre d'extraits effectivement envoyés au LLM dans le prompt — VOLONTAIREMENT
# distinct de NOMBRE_MAX_RESULTATS (Service 5, plus bas) : celui-ci plafonne
# combien de résultats le Service 5 renvoie au total, celui-ci combien d'entre
# eux sont mis dans le prompt Groq. Plus bas que NOMBRE_MAX_RESULTATS à cause du
# quota Groq (12000 tokens/minute, voir le commentaire sur longueur_max_segment
# dans reponse_llm.py) — les deux ne sont pas censés être égaux, ne pas
# "corriger" en les alignant.
NOMBRE_MAX_SOURCES_LLM = _lire_entier("NOMBRE_MAX_SOURCES_LLM", 3)


# ===================== Agent de recherche (Service 6) =====================
# Modèle utilisé par l'agent de recherche (app/agent_recherche.py) pour ses
# décisions internes : choix d'outil, décomposition de question, évaluation
# de la pertinence des résultats. VOLONTAIREMENT distinct de LLM_MODELE : ce
# sont des décisions de classification courtes, un modèle plus léger/rapide
# suffit, et ça évite de faire peser ces appels supplémentaires sur le même
# quota Groq (tokens/minute) que la génération de la réponse finale.
MODELE_AGENT_RAPIDE = _lire("MODELE_AGENT_RAPIDE", "llama-3.1-8b-instant")

# Active la décomposition de question en sous-questions (app/agent_recherche.py,
# _decomposer). DÉSACTIVÉE PAR DÉFAUT : testée le 2026-08-04 sur
# MODELE_AGENT_RAPIDE, elle a scindé des questions mono-sujet de façon
# incorrecte (un cas a coupé une phrase en plein milieu d'une même
# proposition), sans jamais aider sur les cas testés, tout en doublant le
# temps de recherche (chaque sous-question = un appel Service 5 en plus,
# le vrai coût en latence de l'agent, ~3-4s par appel à l'état stable).
# À réévaluer avec un modèle plus capable avant de la réactiver par défaut.
ACTIVER_DECOMPOSITION = _lire("ACTIVER_DECOMPOSITION", "false").lower() == "true"

# Active l'auto-évaluation des résultats et la relance de recherche
# (corrective RAG, app/agent_recherche.py, _rechercher_sous_question) —
# indépendant de ACTIVER_DECOMPOSITION. Désactivable sans toucher au code
# si besoin : l'agent retombe alors sur le seul choix d'outil.
ACTIVER_RETRIEVAL_ITERATIF = _lire("ACTIVER_RETRIEVAL_ITERATIF", "true").lower() == "true"


# ===================== Recherche (Service 5) =====================
SCORE_MINIMUM = _lire_flottant("SCORE_MINIMUM", 0.20)
NOMBRE_CANDIDATS = _lire_entier("NOMBRE_CANDIDATS", 20)
NOMBRE_MAX_RESULTATS = _lire_entier("NOMBRE_MAX_RESULTATS", 5)
