
"""
Modèle de données utilisé par le Service 1 (consolidation).

Document représente un document consolidé depuis PostgreSQL, avec ses
métadonnées et son texte.

Remarque :
Dans le Service 1 actuel, les textes viennent déjà de PostgreSQL.
On crée donc une seule page logique sous forme de dictionnaire :
{"page": 1, "texte": "..."} — Document.pages est une simple liste de ces
dictionnaires, pas d'objets PageDocument.
"""

class Document:
    def __init__(
        self,
        document_id,
        titre,
        type_document,
        version,
        date_publication,
        service_emetteur,
        hash,
        nombre_pages,
        themes=None
    ):
        #propriétées
        self.document_id = document_id
        self.titre = titre
        self.type_document = type_document

        if themes is None:
            self.themes = []
        else:
            self.themes = themes

        self.version = version
        self.date_publication = date_publication
        self.service_emetteur = service_emetteur
        self.hash = hash
        self.nombre_pages = nombre_pages

        # Service 1 = extraction multi-document
        # Ici on garde seulement les pages
        self.pages = []
