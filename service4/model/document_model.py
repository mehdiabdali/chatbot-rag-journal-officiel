"""
Cette classe represente une seule page d'un documenbt PDF

Rôle du fichier :
- représenter une page extraite d'un document PDF ;
- représenter un segment/chunk créé à partir d'un document ;
- représenter un document complet avec ses pages et ses segments ;
- permettre de convertir ces objets en dictionnaires JSON avec to_dict().

Le Service 4 n'utilise pas forcément directement ces classes dans l'API,
car les segments peuvent arriver sous forme de dictionnaires JSON.
Mais la structure de SegmentDocument explique bien ce qu'un segment doit contenir
avant d'être envoyé à Qdrant.

"""
class PageDocument:
    #init c'est comme le constructeur
    def __init__(
        self,
        page,
        #texte finale apres nettoyage
        texte,
        #texte directement extrait du pdf
        texte_pdf="",
        #textes extrait des images dans la page par ocr
        texte_images_ocr="",
        #texte extrait sur toute une page faite pas ocr
        texte_page_ocr="",

        #si aucune section donné alors liste vide
        sections_detectees=None
    ):
        #propriete comme en c#
        self.page = page
        self.texte = texte
        self.texte_pdf = texte_pdf
        self.texte_images_ocr = texte_images_ocr
        self.texte_page_ocr = texte_page_ocr

        if sections_detectees is None:
            self.sections_detectees = []
        else:
            self.sections_detectees = sections_detectees

    def to_dict(self):
        #on transforme l'objet PageDocument en un dico
        #on est obligé pour pouvoir ensuite l'enregistrer en JSON
        return {
            "page": self.page,
            "texte": self.texte,
            "sections_detectees": self.sections_detectees
        }


"""
Cette classe represente un segment/chunk d'un document.

"""
class SegmentDocument:
    #init c'est comme le constructeur
    def __init__(
        self,
        chunk_id,
        document_id,
        titre_document,
        type_document,
        themes,
        page_debut,
        page_fin,
        titre_section,
        texte,
        ordre,
        embedding = None
    ):
        #propriete comme en c#
        self.chunk_id = chunk_id
        self.document_id = document_id
        self.titre_document = titre_document
        self.type_document = type_document

        #si aucun thème donné alors liste vide
        if themes is None:
            self.themes = []
        else:
            self.themes = themes

        self.page_debut = page_debut
        self.page_fin = page_fin
        self.titre_section = titre_section
        self.texte = texte

        #ordre permet de savoir si c'est le 1er, 2e, 3e segment du document
        self.ordre = ordre

        #nombre de mots approximatif du segment
        self.nombre_mots = self.calculer_nombre_mots()

        #Vectorisation 3     
        if embedding is None:
            self.embedding =[]
        else: 
            self.embedding = embedding 

    #le texte a deja ete nettoyé

    def calculer_nombre_mots(self):
        #si le texte est vide alors il y a 0 mot
        if self.texte is None or self.texte.strip() == "":
            return 0

        #split découpe le texte selon les espaces
        #et on renvoie la taille
        return len(self.texte.split())

    def to_dict(self):
        #on transforme l'objet SegmentDocument en un dico
        #on est obligé pour pouvoir ensuite l'enregistrer en JSON
        return {
            "chunk_id": self.chunk_id,
            "document_id": self.document_id,
            "titre_document": self.titre_document,
            "type_document": self.type_document,
            "themes": self.themes,
            "page_debut": self.page_debut,
            "page_fin": self.page_fin,
            "titre_section": self.titre_section,
            "texte": self.texte,
            "ordre": self.ordre,
            "nombre_mots": self.nombre_mots,
            "embedding": self.embedding
        }


"""
Cette classee represente un document complet
elle contient les metadonnées du document et la liste de ces pages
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

        # Service 2 = segmentation 
        # Ici on gardera les segments/chunks du document
        # la liste sera remplie plus tard par le service SegmentationDocument
        self.segments = []

    def ajouter_page(self, page_document):
        self.pages.append(page_document)

    def ajouter_segment(self, segment_document):
        #on ajoute un segment dans la liste des segments du document
        self.segments.append(segment_document)
        
    # Cette méthode transforme l'objet Document en dictionnaire.
    # Cela permet ensuite de l'exporter facilement en JSON.
    def to_dict(self):
        return {
            "document_id": self.document_id,
            "titre": self.titre,
            "type": self.type_document,
            "themes": self.themes,
            "version": self.version,
            "date_publication": self.date_publication,
            "service_emetteur": self.service_emetteur,
            "hash": self.hash,
            "nombre_pages": self.nombre_pages,
            "pages": [page.to_dict() for page in self.pages],

            #nouvelle clé ajoutée pour le Service 2
            #elle contient tous les segments/chunks créés à partir des pages
            "segments": [segment.to_dict() for segment in self.segments]
        }