
"""
Service 6 - schemas.py

Ce fichier définit les modèles de données utilisés par l'API FastAPI.

Il sert à préciser :
- ce que le Service 6 reçoit en entrée ;
- ce que le Service 6 renvoie en sortie.

Les modèles sont créés avec Pydantic.
Pydantic permet à FastAPI de :
- valider automatiquement les données reçues ;
- documenter automatiquement l'API ;
- convertir les données JSON en objets Python.

Ce fichier ne contient pas de logique métier.
Il décrit seulement les formats de requête et de réponse.
"""

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, field_validator


class RequeteChat(BaseModel):
    """
    Requête envoyée au Service 6 sur la route POST /api/chat.

    Champs :
    - question :
        question posée par l'utilisateur.

    - type_document :
        filtre optionnel.
        Exemple : "annonce", "texte_normatif", "decret", etc.
        Ce filtre peut être envoyé au Service 5 pour limiter la recherche.

    - resultats :
        liste optionnelle de résultats déjà renvoyés par le Service 5.
        Si cette liste est vide, le Service 6 appelle lui-même le Service 5.

    - filtres :
        filtres actifs sur la recherche (numero_jo, type_acte...), tels
        qu'envoyés par la gateway au Service 5. Ne sert pas à filtrer ici
        (déjà fait par le Service 5) : sert seulement à préciser le message
        "information introuvable" quand un filtre actif explique l'absence
        de résultat plutôt qu'une vraie absence dans le corpus (voir
        ReponseLLM.generer_reponse_locale).

    Remarque :
    Chaque résultat est un dictionnaire libre, car les segments peuvent contenir
    plusieurs métadonnées différentes :
    score, texte, document_id, titre_document, type_document, page_debut, etc.
    """
    question: str
    type_document: Optional[str] = None
    # None = "pas encore cherché, cherche toi-même" ; [] = "recherche déjà
    # faite (avec ou sans filtres), rien de pertinent trouvé". Ces deux cas
    # doivent rester distincts, sinon un résultat filtré à zéro déclenche à
    # tort une nouvelle recherche sans les filtres d'origine.
    resultats: Optional[List[Dict[str, Any]]] = None

    @field_validator("question")
    @classmethod
    def question_non_vide(cls, valeur):
        # Sans ce contrôle, une question vide/blanche atteignait
        # ReponseLLM.generer_reponse (qui lève un ValueError non rattrapé
        # nulle part) et remontait en 500 brut au lieu d'un 422 propre.
        if valeur is None or valeur.strip() == "":
            raise ValueError("La question ne peut pas être vide.")
        return valeur
    filtres: Optional[Dict[str, Any]] = None


class RequeteCorrection(BaseModel):
    """
    Requête envoyée au Service 6 sur la route POST /api/corriger.

    historique :
        tours précédents de la discussion en cours, du plus ancien au plus
        récent : [{"question": ..., "reponse": ...}, ...]. Optionnel — sans
        lui, le comportement est inchangé (simple correction orthographe/
        accents). Avec lui, le LLM peut aussi reformuler une question de
        suivi ("et l'article 12 ?") en question autonome et complète, en
        s'appuyant sur ce contexte.
    """
    question: str
    historique: Optional[List[Dict[str, str]]] = None


class ReponseCorrection(BaseModel):
    """
    Réponse renvoyée par /api/corriger.

    question :
        question d'origine, telle qu'envoyée.

    question_corrigee :
        question corrigée (orthographe/accents) par le LLM, utilisée pour
        la recherche côté Service 5. Identique à "question" si Groq n'est
        pas configuré ou si la correction échoue.

    On ajoute le sttaut pour savoir si la question est trop vague ou non
    """
    question: str
    question_corrigee: str
    question_trop_vague: bool = False


class ReponseChat(BaseModel):
    """
    Réponse renvoyée par le Service 6 après génération.

    Champs :
    - message :
        message technique indiquant que la réponse a été générée.

    - question :
        question initiale de l'utilisateur.

    - reponse :
        réponse finale générée par le LLM ou par la réponse locale.

    - nombre_sources :
        nombre de sources réellement renvoyées.

    - sources :
        liste des sources utilisées pour répondre.
        Si l'information est introuvable, cette liste doit être vide.

    - portee_generale :
        True si la question portait sur un acte/document entier, False si
        elle portait sur un point précis, None si le LLM n'a pas indiqué de
        marqueur PORTEE (réponse locale, erreur Groq, réponse introuvable...).
        Utilisé par la gateway pour décider si le lecteur PDF doit sauter à
        un extrait précis ou simplement s'ouvrir sur le document.
    """
    message: str
    question: str
    reponse: str
    nombre_sources: int
    sources: List[Dict[str, Any]]
    portee_generale: Optional[bool] = None