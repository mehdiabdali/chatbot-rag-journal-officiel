"""
Modèles métier utilisés par le pipeline RAG.

Ce fichier définit les objets Python manipulés par les services :
- PageDocument : représente une page extraite d'un document ;
- SegmentDocument : représente un chunk produit par le Service 2 ;
- Document : représente un document complet avec ses pages et ses segments.

Ces classes permettent de structurer les données avant leur conversion en JSON
et leur transmission aux services suivants.

"""
class PageDocument:
    """
    Représente une page extraite d'un document.

    Une page contient le texte final utilisé par le pipeline, ainsi que des
    champs optionnels permettant de conserver l'origine du texte lorsqu'il vient
    du PDF ou de l'OCR.

    """
    #init c'est comme le constructeur
    def __init__(
        #initialise une page comme document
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
        """
        Convertit la page en dictionnaire compatible JSON.

        Cette méthode est utilisée pour exporter ou transmettre les données
        entre les services du pipeline.

        on est obligé pour pouvoir ensuite l'enregistrer en JSON
        
        """
        return {
            "page": self.page,
            "texte": self.texte,
            "sections_detectees": self.sections_detectees
        }



class SegmentDocument:
    """
    Représente un segment/chunk d'un document

    Un segment correspond à une portion de texte produite par le Service 2.
    Il contient le texte du chunk, les métadonnées du document d'origine et
    un champ embedding qui sera rempli plus tard par le Service 3.
    
    """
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
        """
        Calcule une estimation simple du nombre de mots du segment.

        Cette information sert à vérifier la taille des chunks et peut aussi
        être transmise aux services suivants comme métadonnée.

        """
        #si le texte est vide alors il y a 0 mot
        if self.texte is None or self.texte.strip() == "":
            return 0

        #split découpe le texte selon les espaces
        #et on renvoie la taille
        return len(self.texte.split())

    def to_dict(self):
        """
        Convertit le segment en dictionnaire compatible JSON.

        Le résultat peut ensuite être envoyé au Service 3 ou indexé plus tard
        dans Qdrant après vectorisation.

        """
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



class Document:
    """
    Représente un document complet dans le pipeline RAG.

    Le document contient ses métadonnées principales, la liste de ses pages
    produites par le Service 1 et la liste de ses segments produits par
    le Service 2.
    """
    def __init__(
        #on initialise un doc complet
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
        """
        Ajoute une page au document.

        Cette méthode est utilisée lors de la construction du document après
        l'extraction ou la consolidation du texte.
        """
        self.pages.append(page_document)

    def ajouter_segment(self, segment_document):
        """
        Ajoute un segment au document.

        Les segments sont créés par le Service 2 à partir du texte des pages.
        """
        #on ajoute un segment dans la liste des segments du document
        self.segments.append(segment_document)
        
    # Cette méthode transforme l'objet Document en dictionnaire.
    # Cela permet ensuite de l'exporter facilement en JSON.
    def to_dict(self):
        """
        Convertit le document complet en dictionnaire compatible JSON.

        Le dictionnaire contient les métadonnées, les pages et les segments.
        Cette structure peut être sauvegardée ou transmise à un autre service.
        
        """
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