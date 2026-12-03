"""
Service 6 - main.py

Ce fichier est le point d'entrée FastAPI du Service 6.

Rôle du Service 6 :
- recevoir une question utilisateur depuis le frontend, le gateway ou un autre service ;
- récupérer éventuellement les résultats déjà fournis par le Service 5 ;
- sinon demander au Service 5 de faire la recherche ;
- envoyer la question et les segments pertinents au générateur de réponse LLM ;
- renvoyer une réponse finale avec les sources utilisées.

Ce fichier expose les routes API du service :
- GET /        : vérifie que le service est démarré ;
- GET /health  : route de santé utilisée pour vérifier que le service fonctionne ;
- POST /api/chat : route principale pour générer une réponse.

La vraie logique métier n'est pas ici.
Elle est déléguée à la classe ServiceReponse dans app/service.py.
"""

from fastapi import FastAPI
from app.schemas import RequeteChat, ReponseChat, RequeteCorrection, ReponseCorrection
from app.service import ServiceReponse


# Création de l'application FastAPI.
# FastAPI permet de créer facilement une API web en Python.
app = FastAPI(
    title="Service 6 - Réponse LLM",
    description="Service de génération de réponse pour le RAG Journal Officiel.",
    version="1.0.0",
)


# Création d'une instance du service applicatif.
# Cette classe contient la logique principale :
# appel du Service 5, génération de réponse, gestion des sources.
service_reponse = ServiceReponse()


@app.get("/")
def accueil():
    """
    Route d'accueil du Service 6.

    Elle permet simplement de vérifier dans un navigateur ou avec une requête HTTP
    que le service est bien lancé.
    """
    return {
        "service": "Service 6 - Réponse LLM",
        "status": "ok",
    }


@app.get("/health")
def health():
    """
    Route de vérification de santé du service.
    Elle est utile avec Docker, le gateway ou les tests automatiques.
    Elle permet de savoir si le Service 6 est disponible.
    """
    return {
        "status": "ok",
        "service": "service-6-reponse",
    }


@app.post("/api/chat", response_model=ReponseChat)
def generer_reponse(requete: RequeteChat):
    """
    Route principale du Service 6.

    Entrée :
    - question : question posée par l'utilisateur ;
    - type_document : filtre optionnel envoyé au Service 5 ;
    - resultats : liste optionnelle de résultats déjà récupérés par le Service 5.

    Fonctionnement :
    - si les résultats sont fournis dans la requête, le Service 6 les utilise ;
    - sinon, le Service 6 appelle automatiquement le Service 5 ;
    - ensuite, il génère une réponse avec le LLM ;
    - enfin, il renvoie une réponse structurée avec les sources.

    Sortie :
    - message ;
    - question ;
    - reponse ;
    - nombre_sources ;
    - sources.
    """
    return service_reponse.generer(
        question=requete.question,
        resultats=requete.resultats,
        type_document=requete.type_document,
        filtres=requete.filtres,
    )


@app.post("/api/corriger", response_model=ReponseCorrection)
def corriger(requete: RequeteCorrection):
    """
    Corrige l'orthographe/les accents d'une question via le LLM, sans
    lancer de recherche ni générer de réponse.

    Utilisée par la gateway AVANT d'appeler le Service 5 : beaucoup de
    questions sont tapées sans accents ("arrete" au lieu de "arrête"), alors
    que l'index Qdrant contient des documents correctement accentués. La
    recherche par mots-clés du Service 5 est sensible aux accents et ne les
    retrouve donc jamais sans cette correction préalable.

    Si un historique de discussion est fourni, cette route reformule aussi
    les questions de suivi ("et l'article 12 ?") en question autonome avant
    la recherche (voir ReponseLLM.corriger_question).
    """
    return service_reponse.corriger(question=requete.question, historique=requete.historique)