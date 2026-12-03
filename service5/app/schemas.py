from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, field_validator

# Seuls champs réellement filtrables (index de payload créés par le
# Service 4, voir champs_filtrables dans indexation_document.py) et
# effectivement exposés côté client via /api/filtres — une clé en dehors
# de cette liste ne correspondrait de toute façon à aucun index et
# produirait un filtre silencieusement vide, ou une erreur profonde côté
# qdrant-client si la valeur a une forme inattendue (liste, dict...).
CHAMPS_FILTRES_AUTORISES = {"type_acte", "numero_jo", "service_emetteur", "type_document"}


class RequeteRecherche(BaseModel):
    """
    modèle de requête envoyée au Service 5.

    Ce modèle décrit le JSON attendu par la route POST /api/search.

    """

    #question utilisateur à transformer en embedding
    question: str

    # Mots-clés d'expansion (avec synonymes du domaine juridique/
    # administratif sénégalais, ex. "startup" pour "jeune entreprise
    # innovante"), générés côté Service 6 (voir CorrecteurQuestion.corriger)
    # à partir de la même question. Utilisés UNIQUEMENT pour le canal
    # sparse/BM25 de la recherche hybride (recherche_hybride) — la
    # recherche dense continue de se baser sur "question". None (valeur par
    # défaut) : le sparse retombe sur "question" elle-même, comportement
    # inchangé.
    mots_cles_expansion: Optional[str] = None

    top_k: Optional[int] = Field(
        default=5,
        ge=1,
        le=50,
        description="Nombre de résultats à renvoyer (entre 1 et 50).",
    )

    #filtres optionnels appliqués à la recherhce Qdrant
    filtres: Optional[Dict[str, Any]] = None

    @field_validator("question")
    @classmethod
    def question_non_vide(cls, valeur):
        if valeur is None or valeur.strip() == "":
            raise ValueError("La question ne peut pas être vide.")
        return valeur

    @field_validator("filtres")
    @classmethod
    def filtres_valides(cls, valeur):
        if valeur is None:
            return valeur

        cles_inconnues = set(valeur.keys()) - CHAMPS_FILTRES_AUTORISES
        if cles_inconnues:
            raise ValueError(
                f"Filtre(s) non reconnu(s) : {sorted(cles_inconnues)}. "
                f"Champs filtrables : {sorted(CHAMPS_FILTRES_AUTORISES)}."
            )

        for cle, val in valeur.items():
            if val is not None and not isinstance(val, (str, int, float, bool)):
                raise ValueError(
                    f"Valeur de filtre invalide pour '{cle}' : attendu texte/nombre/booléen, "
                    f"reçu {type(val).__name__}."
                )

        return valeur


class ReponseRecherche(BaseModel):
    """
    Réponse renvoyée par le Service 5.

    Cette réponse indique :
    - si la recherche s'est bien exécutée ;
    - si les résultats sont suffisamment fiables ;
    - le meilleur score trouvé ;
    - le seuil minimum utilisé ;
    - les segments retenus.

    """
    success: bool
    message: str

    question: str
    fiable: bool

    nombre_resultats: int
    meilleur_score: Optional[float] = None
    seuil_score_minimum: float

    resultats: List[Dict[str, Any]]


class ReponseFiltresDisponibles(BaseModel):
    """
    Réponse renvoyée par /api/filtres.

    Liste les valeurs réellement présentes dans Qdrant pour les champs
    filtrables, afin que le front (ou le widget) puisse proposer un menu
    déroulant plutôt qu'un champ texte libre — évite les filtres tapés à la
    main qui ne correspondent à rien (voir le bug corrigé plus tôt où un
    filtre invalide faisait perdre les résultats silencieusement).

    types_acte : les seules valeurs actuellement présentes ("texte
    normatif", "annonce") — pas de distinction Décret/Loi/Arrêté au niveau
    de ce champ pour l'instant.
    numeros_jo : tous les numéros de Journal Officiel indexés.
    services_emetteurs : tous les services émetteurs distincts (~300).
    types_document : identique à types_acte dans les données actuelles,
    exposé séparément pour rester fidèle au champ réellement filtré.
    """
    types_acte: List[str]
    numeros_jo: List[str]
    services_emetteurs: List[str]
    types_document: List[str]
