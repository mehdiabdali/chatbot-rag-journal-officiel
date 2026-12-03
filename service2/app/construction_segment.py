import re
import unicodedata

from model.document_model import SegmentDocument


class ConstructeurSegment:
    """
    Construit un SegmentDocument (+ métadonnées Journal Officiel) à partir
    d'un document et d'un morceau de texte déjà découpé.

    Cette classe ne décide jamais où couper le texte : elle se contente de
    nettoyer/normaliser des chaînes et d'assembler le résultat final. Elle
    est séparée de SegmentationDocument pour ne pas mélanger cette
    construction de données avec les stratégies de découpage (articles,
    titres juridiques, blocs...).
    """

    def nettoyer_texte(self, texte):
        """
        Nettoie et normalise le texte récupéré depuis SQL.

        Ici, on ne fait pas d'OCR. On normalise seulement le texte déjà
        extrait avant qu'il n'arrive dans ce service.

        Cette méthode se limite donc à :
        - uniformiser les caractères Unicode ;
        - supprimer certains espaces invisibles ;
        - normaliser les retours à la ligne ;
        - placer certains mots-clés juridiques en début de ligne ;
        - supprimer les lignes vides.
        """

        if texte is None:
            return ""

        texte = str(texte)
        texte = unicodedata.normalize("NFKC", texte)
        texte = texte.replace(chr(160), " ").replace(chr(0x200b), "")
        texte = texte.replace("\r\n", "\n").replace("\r", "\n")

        mots_cles = [
            "ARTICLE",
            "Article",
            "Art.",
            "ART.",
            "CHAPITRE",
            "Chapitre",
            "TITRE",
            "Titre",
            "SECTION",
            "Section",
            "SOUS-SECTION",
            "Sous-section",
        ]

        # Les mots-clés juridiques sont replacés en début de ligne pour
        # faciliter leur détection par les expressions régulières de
        # segmentation.
        #
        # \.? optionnel après le mot-clé : certains documents source
        # écrivent "Article. 3.-" (point juste après "Article", avant
        # l'espace et le numéro) au lieu de "Article 3.-". Sans cette
        # tolérance, aucun retour à la ligne n'était inséré avant ce
        # marqueur, et l'article restait fusionné avec le précédent (voir
        # CLAUDE.md, bug root-causé le 2026-07-22 sur texte_normatif_5041).
        for mot in mots_cles:
            texte = re.sub(rf"\s+({re.escape(mot)}\.?\s+)", r"\n\1", texte)

        lignes = [ligne.strip() for ligne in texte.split("\n")]
        lignes = [ligne for ligne in lignes if ligne]

        texte = "\n".join(lignes)
        texte = re.sub(r"[ \t]+", " ", texte)

        return texte.strip()

    def compter_mots(self, texte):
        """
        Calcule une estimation simple du nombre de mots.

        Cette valeur sert à décider si un texte doit être conservé tel
        quel, fusionné avec un autre morceau ou découpé en plusieurs blocs.
        """
        if not texte:
            return 0

        return len(str(texte).split())

    def get_attr(self, objet, nom, valeur_defaut=None):
        """
        Récupère un champ depuis un dictionnaire ou un objet Python.

        Cette méthode évite de dupliquer la logique d'accès aux données,
        car le Service 2 peut recevoir aussi bien des dictionnaires JSON
        que des objets construits côté Python.
        """
        if objet is None:
            return valeur_defaut

        if isinstance(objet, dict):
            return objet.get(nom, valeur_defaut)

        return getattr(objet, nom, valeur_defaut)

    def get_first_attr(self, objet, noms, valeur_defaut=None):
        """
        Récupère la première valeur disponible parmi plusieurs noms possibles.

        Cette méthode permet de gérer les alias de champs entre les
        services, par exemple document_id, id_document ou id.
        """
        for nom in noms:
            valeur = self.get_attr(objet, nom, None)
            if valeur is not None and valeur != "":
                return valeur

        return valeur_defaut

    def set_attr_si_possible(self, objet, nom, valeur):
        """
        Ajoute une métadonnée au segment.

        Seul appelant : ajout dynamique des métadonnées JO sur un
        SegmentDocument (classe Python normale, pas de __slots__) — setattr
        y réussit donc toujours, pas de repli nécessaire.
        """
        setattr(objet, nom, valeur)

    def recuperer_texte_document(self, document):
        """
        Récupère le texte complet d'un document.

        Le texte peut venir :
        - d'une liste de pages sous forme de dictionnaires ;
        - d'une liste d'objets PageDocument ;
        - directement d'un champ texte, content ou texte_document ;
        - fallback texte/content directement sur le document.

        Cette souplesse permet au Service 2 d'accepter plusieurs formats
        produits par le Service 1 ou par l'ingestion PostgreSQL.
        """

        pages = self.get_attr(document, "pages", [])
        textes = []

        if pages:
            for page in pages:
                if isinstance(page, dict):
                    texte_page = page.get("texte") or page.get("content") or ""
                else:
                    texte_page = getattr(page, "texte", "") or getattr(page, "content", "")

                if texte_page:
                    textes.append(str(texte_page))

        if textes:
            return "\n".join(textes)

        return self.get_first_attr(
            document,
            ["texte", "content", "texte_document"],
            "",
        )

    def construire_segment(
        self,
        document,
        texte,
        titre_section,
        ordre,
        page_debut=1,
        page_fin=1,
    ):
        """
        Crée un objet SegmentDocument à partir d'un morceau de texte.

        Le segment créé contient :
        - le texte du chunk ;
        - son identifiant unique ;
        - son ordre dans le document ;
        - le titre de section ;
        - les informations du document source ;
        - les métadonnées utiles pour Qdrant et pour l'affichage des sources.

        Ces métadonnées seront utilisées plus tard par les services de
        vectorisation, d'indexation, de recherche et de génération de réponse.
        """

        texte = self.nettoyer_texte(texte)
        nombre_mots = self.compter_mots(texte)

        document_id = self.get_first_attr(
            document,
            ["document_id", "id_document", "id"],
            "document",
        )

        titre_document = self.get_first_attr(
            document,
            ["titre", "titre_document", "title"],
            document_id,
        )

        type_document = self.get_attr(document, "type_document", None)
        themes = self.get_attr(document, "themes", []) or []

        # Les métadonnées JO peuvent être imbriquées sous "metadonnees" (format
        # service-1) ou directement à la racine — on cherche dans les deux endroits.
        meta = (self.get_attr(document, "metadonnees", {}) or {})

        type_acte = self.get_first_attr(
            document,
            ["type_acte", "type_texte"],
            None,
        ) or meta.get("type_acte")

        numero_jo = self.get_first_attr(
            document,
            ["numero_jo", "numero_journal", "id_journal"],
            None,
        ) or meta.get("numero_jo")

        numero_acte = self.get_first_attr(
            document,
            ["numero_acte", "number", "numero_texte"],
            None,
        ) or meta.get("numero_acte")

        date_publication = (
            self.get_attr(document, "date_publication", None) or meta.get("date_publication")
        )
        service_emetteur = (
            self.get_attr(document, "service_emetteur", None) or meta.get("service_emetteur")
        )

        chemin_minio = self.get_first_attr(
            document,
            ["chemin_minio", "minio_path", "path_minio", "chemin_pdf", "pdf_path"],
            None,
        ) or meta.get("chemin_minio")

        chunk_id = f"{document_id}_chunk_{ordre}"

        segment = SegmentDocument(
            chunk_id=chunk_id,
            document_id=document_id,
            titre_document=titre_document,
            type_document=type_document,
            themes=themes,
            page_debut=page_debut,
            page_fin=page_fin,
            titre_section=titre_section,
            texte=texte,
            ordre=ordre
        )

        type_texte = type_acte or type_document
        id_journal = f"jo_{numero_jo}" if numero_jo else None

        metadonnees_jo = {
            "type_acte": type_acte,
            "type_texte": type_texte,
            "titre_texte": titre_document,
            "id_texte": document_id,
            "numero_jo": numero_jo,
            "numero_journal": numero_jo,
            "id_journal": id_journal,
            "numero_acte": numero_acte,
            "date_publication": date_publication,
            "service_emetteur": service_emetteur,
            "chemin_minio": chemin_minio,
            "id_section": titre_section,
            "page": page_debut,
            "tokens": nombre_mots,
        }

        # Les métadonnées sont ajoutées dynamiquement au segment afin de
        # rester disponibles pour les services suivants, notamment
        # l'indexation Qdrant.
        for nom, valeur in metadonnees_jo.items():
            self.set_attr_si_possible(segment, nom, valeur)

        return segment
