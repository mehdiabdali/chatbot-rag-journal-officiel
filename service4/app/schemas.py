"""
Schémas Pydantic du Service 4 : Indexation Qdrant.

Rôle du fichier :
- définir la structure des requêtes reçues par l'API ;
- définir la structure des réponses renvoyées par l'API ;
- vérifier automatiquement que les données envoyées respectent le format attendu.

Dans FastAPI, les schémas Pydantic servent à :
- valider les données entrantes ;
- documenter automatiquement l'API dans Swagger ;
- éviter de recevoir des données totalement incohérentes.

Ici, le Service 4 reçoit principalement :
- des segments déjà vectorisés par le Service 3 ;
- des métadonnées à mettre à jour dans Qdrant.

Il renvoie principalement :
- le nombre de segments indexés ;
- les informations de la collection Qdrant ;
- le résultat d'une mise à jour de métadonnées.

"""


from typing import Any, Dict, List
from pydantic import BaseModel, Field


class RequeteIndexation(BaseModel):
    """
    Modèle de rquête reçue par le Service 4.
    cette requete est uitilissé quand on veut indexer des segments vectorisés dans Qdrant

    Les segments doivent déjà contenir :
    - texte
    - embedding
    - chunk_id
    - document_id
    - métadonnées JO

    """
    segments: List[Dict[str, Any]] = Field(default_factory=list)


class ReponseIndexation(BaseModel):
    """
    modele de reponse pour la route POST /api/index
    Cette reponse indique :
    -si l'indexaction s'est terminée 
    -combien de segments ont reelement été indexés dans Qdrant

    ATTENTION 
    le nb retourné peut etre inferieur au nombre de segments recus
    
    """
    message: str
    nombre_segments_indexés: int


class ReponseInformations(BaseModel):
    """
    modele de reponse pour la route GET / api/coolection
    cette route permet de verifier l'etat de la collection Qdrant
    
    """
    existe: bool
    collection: str
    nombre_points: int
    dimension: Any

class RequeteMajMetadonnees(BaseModel):
    """
    Modèle de requezte pour la route POST / api/update-metadata.
    cette requete sert à mettre à jour uniquement les metadonnées d'un document deja indexe dans Qdrant

    attention : 
    -one ne recalcule pas les embedding 
    - on ne modifie pas les vecteurs 
    -on modifie seulement le payload
  
    """
    #id du doc que l'on veut mettre à jour
    document_id: str

    #dico contenant les metadonnes à ajouter ou modifier dans le payload
    metadonnees: Dict[str, Any] = Field(default_factory=dict)


class ReponseMajMetadonnees(BaseModel):
    """
    modele de reponse pour la route POST /api/update-metadata.
    """
    document_id: str
    mis_a_jour: int