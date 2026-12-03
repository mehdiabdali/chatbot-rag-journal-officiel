"""
Configuration centrale du projet.

Ce fichier regroupe les paramètres utilisés par les différents services.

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
# jo_segments_hybride : collection réellement utilisée en prod depuis le
# 2026-07-15 (jo_segments, l'ancienne, a été supprimée). Ce défaut ne
# compte que pour un environnement sans .env/docker-compose (ex. tests
# locaux) — la vraie valeur de prod vient toujours de l'environnement.
COLLECTION_QDRANT = _lire("COLLECTION_QDRANT", "jo_segments_hybride")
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
# 40 depuis le 2026-07-29 (20 avant) : le diagnostic pipeline des questions
# qui ne marchent pas a montré que plusieurs bons chunks trouvés par le
# sparse/BM25 aux rangs 12-17 étaient perdus à la fusion RRF faute de place
# dans un pool de 20 — avant même que le reranker (configuré pour 30
# candidats, donc jamais servi à pleine capacité) puisse les repêcher.
NOMBRE_CANDIDATS = _lire_entier("NOMBRE_CANDIDATS", 40)
NOMBRE_MAX_RESULTATS = _lire_entier("NOMBRE_MAX_RESULTATS", 5)


# ===================== Recherche hybride (LIVE en prod depuis le 2026-07-15) =====================
# Vecteur sparse BM25 (fastembed, modèle Qdrant/bm25) en plus du vecteur
# dense existant, fusionnés nativement côté Qdrant (Fusion.RRF) au lieu du
# scoring mots-clés fait à la main (recherche_par_mots_cles) — voir mémoire
# service5-boilerplate-wrong-document-bug pour le problème que ça corrige
# (pas de vraie pondération IDF, un nom propre rare comme "SENTER" ne pèse
# pas plus qu'un mot courant comme "société").
#
# Nécessite la collection jo_segments_hybride (voir scripts/migrer_hybride.py).
ACTIVER_RECHERCHE_HYBRIDE = _lire("ACTIVER_RECHERCHE_HYBRIDE", "true").lower() == "true"
MODELE_SPARSE = _lire("MODELE_SPARSE", "Qdrant/bm25")
NOM_VECTEUR_SPARSE = _lire("NOM_VECTEUR_SPARSE", "texte_sparse")

# Constante k du RRF (score = somme de 1/(k+rang) sur les pools dense et
# sparse). 2 = défaut natif de Qdrant quand on utilise l'enum Fusion.RRF
# nu (c'était notre comportement avant l'ajout de cette variable - donc ce
# défaut ne change rien tant qu'on ne touche pas la variable
# d'environnement). Un k petit favorise fortement être #1 dans UNE SEULE
# des deux listes ; un k plus grand (ex. 60, valeur "classique" du papier
# Cormack et al. 2009) aplatit et favorise le consensus entre dense et
# sparse plutôt que la victoire nette d'une seule modalité. À valider sur
# grand_echantillon_texte_normatif.json avant de changer la valeur en prod.
RRF_K = _lire_entier("RRF_K", 2)


# ===================== Reranking (Service 5) =====================
# Cross-encoder appliqué sur les meilleurs candidats après la fusion
# vectorielle + mots-clés, pour mieux départager les chunks d'un même
# document. Voir memoire "service5-reranker-future-guardrails" pour les
# raisons des garde-fous ci-dessous (bypass référence exacte, blend au
# lieu de remplacement, etc.) : ce ne sont pas des choix arbitraires, ce
# sont des regressions déjà observées lors de tentatives précédentes.
ACTIVER_RERANKING = _lire("ACTIVER_RERANKING", "true").lower() == "true"
MODELE_RERANKER = _lire("MODELE_RERANKER", "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1")

# Nombre de meilleurs candidats (par score de fusion) envoyés au reranker.
# Au-delà, le candidat n'est de toute façon pas assez bien classé pour
# espérer remonter dans le top_k final. Aligné sur NOMBRE_CANDIDATS (40)
# depuis le 2026-07-29 : un candidat trouvé par une seule modalité à un
# rang profond (ex. sparse rang 13) a un score de fusion faible et serait
# coupé par un cutoff plus bas, alors que c'est précisément lui que le
# reranker doit pouvoir repêcher.
NOMBRE_CANDIDATS_RERANK = _lire_entier("NOMBRE_CANDIDATS_RERANK", 40)

# Poids du score reranker dans le score final (blend, jamais un simple
# remplacement) : score_final = POIDS_RERANKER * score_reranker
#                              + (1 - POIDS_RERANKER) * score_fusion
POIDS_RERANKER = _lire_flottant("POIDS_RERANKER", 0.6)

# Si, après reranking, le meilleur score obtenu passe sous ce seuil, on
# considère que le reranker a rejeté des candidats qui étaient pourtant
# valables (cas observé : correcte-chunk absent du pool, ou question hors
# de portée sémantique du cross-encoder) et on revient au classement
# d'avant reranking plutôt que de renvoyer une réponse vide.
SEUIL_RERANKER = _lire_flottant("SEUIL_RERANKER", 0.3)
