"""
SService 1 — Consolidation depuis PostgreSQL.

Ce service lit les documents déjà présents dans la base PostgreSQL.

Conformément au cahier des charges, ce service ne fait PAS d'extraction
primaire : les textes sont déjà dans PostgreSQL. Son rôle est de LIRE la
base existante (en lecture seule), de construire un document normalisé par
ligne, et de préparer ses métadonnées pour les services suivants.

Il ne fait pas encore de segmentation, de vectorisation ou d indexation Qdrant.

Son rôle est de transformer chaque ligne SQL en document normalisé contenant :
- un identifiant stable ;
- un titre ;
- un type de document ;
- un texte ;
- une page logique ;
- des métadonnées du Journal Officiel.

La sortie de ce service sera ensuite envoyée au Service 2 pour être segmentée.

Il y a deux classes :
DocumentConsolide : représente un document récupéré depuis PostgreSQL avec ses métadonnées (id_source, document, metadonnees).
c'est une boite de données qui stocke le resultat de la consolitionDoc

ConsolidationDocument : gère la consolidation des documents depuis la base PostgreSQL.
c'est une classe de traitement qui crée les documents et ajoite bles metadonnées
"""

from sqlalchemy import create_engine, text

from model.document_model import Document

from config import DATABASE_URL, TAILLE_LOT_SQL


def _en_texte(valeur):
    """Convertit proprement une valeur SQL (date, nombre...) en texte, ou None."""
    if valeur is None:
        return None
    return str(valeur)


class DocumentConsolide:
    """
    Représente un document récupéré depuis PostgreSQL avec ses métadonnées.

    Les métadonnées seront recopiées sur chaque segment après
    la segmentation (étape faite par l'orchestrateur).


    Cet objet contient :
    - id_source : l'identifiant de la ligne SQL d'origine ;
    - document : l'objet Document normalisé ;
    - metadonnees : les informations du Journal Officiel à conserver.

    Il sert de pont entre :
    - la base SQL ;
    - le Service 2 de segmentation ;
    - les payloads qui seront plus tard stockés dans Qdrant.

    """

    # constructeur 
    # il inuitalise les attrivuts de l'obkets au moment de sa création
    def __init__(self, id_source, document, metadonnees):
        self.id_source = id_source        # id de la ligne en base
        self.document = document          # objet Document (pour la segmentation)
        self.metadonnees = metadonnees    # dict des métadonnées JO


class ConsolidationDocument:
    def __init__(self, database_url=DATABASE_URL):
        # Connexion SQL (PostgreSQL via l'URL de config), en lecture.
        #
        # client_encoding="utf8" est fixé explicitement pour PostgreSQL : ça
        # ne corrige aucun bug connu (les caractères accentués lus ici se
        # sont toujours révélés corrects une fois vérifiés octet par octet —
        # un "�" observé un temps dans les logs venait d'un problème
        # d'affichage terminal, pas d'une vraie corruption des données),
        # mais c'est une bonne pratique de ne pas dépendre de la négociation
        # d'encodage implicite entre psycopg2/libpq et le serveur (elle
        # dépend de variables invisibles depuis ce code, comme
        # PGCLIENTENCODING ou la locale de l'hôte). SQLite (utilisé en
        # local/tests) ne connaît pas ce paramètre, donc on ne le passe que
        # pour PostgreSQL.
        connect_args = {}
        if database_url.startswith("postgresql"):
            connect_args["client_encoding"] = "utf8"

        self.moteur = create_engine(database_url, connect_args=connect_args)


    # ------------------------------------------------------------------
    # Lecture SQL paginée (keyset par-dessus la requête de base)
    # ------------------------------------------------------------------
    def lire_lot(self, requete_base, colonne_id, dernier_id):
        """
        Lit un lot de documents depuis PostgreSQL
        elle lit par paquet au lieu de tout charger en mémoire d'un coup.
        
        Cette méthode utilise une pagination par identifiant :
        - si dernier_id est None, on lit depuis le début ;
        - sinon, on lit uniquement les lignes avec un id supérieur à dernier_id.
        
        Cela permet de traiter la base progressivement sans tout charger en mémoire.
        
        Pagination "keyset" (WHERE id > :dernier_id) : reste rapide même sur de gros volumes, contrairement à OFFSET.

        
        Paramètres :
        - requete_base : requête SQL définie dans mapping_sql.py ;
        - colonne_id : colonne utilisée pour ordonner les résultats ;
        - dernier_id : dernier identifiant traité lors du lot précédent.
        
        Retour :
        - liste de lignes SQL transformées en dictionnaires Python.

        """
        if dernier_id is None:
            requete = text(
                # on recupère les premiers documents
                f"SELECT * FROM ({requete_base}) AS sous_requete "
                f"ORDER BY sous_requete.{colonne_id} ASC LIMIT :limite"
            )
            parametres = {"limite": TAILLE_LOT_SQL}
        else:
            requete = text(
                # on recupère les documents suivants à partir du dernier id
                f"SELECT * FROM ({requete_base}) AS sous_requete "
                f"WHERE sous_requete.{colonne_id} > :dernier_id "
                f"ORDER BY sous_requete.{colonne_id} ASC LIMIT :limite"
            )
            parametres = {"dernier_id": dernier_id, "limite": TAILLE_LOT_SQL}

        with self.moteur.connect() as connexion:
            resultat = connexion.execute(requete, parametres)
            # on retourne les lignes SQL sous forme de dictionnaires 
            return [dict(ligne._mapping) for ligne in resultat]

    def compter_lot(self, requete_base, colonne_id):
        """
        Compte le nombre réel de lignes disponibles pour une source, avec
        l'id min et max.

        Sert de vérité de référence indépendante du checkpoint : l'orchestrateur
        d'ingestion (OrchestrateurIngestion.ingerer_source) compare ce
        comptage à ce qu'il a effectivement traité, pour détecter un trou de
        couverture plutôt que de faire confiance uniquement au "dernier_id"
        mémorisé (qui peut venir d'un run précédent contre une autre base).
        """
        requete = text(
            f"SELECT COUNT(*) AS total, "
            f"MIN(sous_requete.{colonne_id}) AS id_min, "
            f"MAX(sous_requete.{colonne_id}) AS id_max "
            f"FROM ({requete_base}) AS sous_requete"
        )

        with self.moteur.connect() as connexion:
            ligne = connexion.execute(requete).fetchone()
            if ligne is None:
                return {"total": 0, "id_min": None, "id_max": None}
            return dict(ligne._mapping)

    # ------------------------------------------------------------------
    # Construction d'un document consolidé à partir d'une ligne SQL
    # on transforme nla ligne SQL en document utilisable par le pipeline RAG
    # ------------------------------------------------------------------
    def consolider_ligne(self, source, ligne):
        #onr ecupère l'id de la ligne et le type de document
        id_ligne = ligne["id"]
        type_document = source["type_document"]

        # ID stable et lisible : ex "texte_normatif_4217".
        #on cree le doc id
        document_id = f"{type_document}_{id_ligne}".replace(" ", "_")

        #on nettoie le texte de la ligne SQL pour éviter les espaces inutiles
        texte = ligne.get("texte")
        texte = str(texte).strip() if texte else ""

        titre = ligne.get("titre") or document_id

        # on cree l'objet document avec les informations de la ligne SQL
        document = Document(
            document_id=document_id,
            titre=str(titre),
            type_document=type_document,
            version=None,
            date_publication=_en_texte(ligne.get("date_publication")),
            service_emetteur=ligne.get("service_emetteur"),
            hash=None,
            nombre_pages=1,
            themes=[],
        )

        # Le texte est déjà extrait en une seule "page" logique.
        document.pages = [{"page": 1, "texte": texte}]

        # Métadonnées du Journal Officiel à conserver jusqu'à Qdrant.
        metadonnees = {
            "numero_jo": ligne.get("numero_jo"),
            "numero_acte": ligne.get("numero_acte"),
            "date_publication": _en_texte(ligne.get("date_publication")),
            "type_acte": ligne.get("type_acte"),
            "service_emetteur": ligne.get("service_emetteur"),
            "chemin_minio": ligne.get("chemin_minio"),
        }

        return DocumentConsolide(id_ligne, document, metadonnees)

    def appliquer_metadonnees(self, metadonnees, segments):
        """
        Recopie les métadonnées du document sur chacun de ses segments.
        Elles seront stockées dans le payload Qdrant (filtres + affichage
        des sources).
        """
        for segment in segments:
            segment.numero_jo = metadonnees.get("numero_jo")
            segment.numero_acte = metadonnees.get("numero_acte")
            segment.date_publication = metadonnees.get("date_publication")
            segment.type_acte = metadonnees.get("type_acte")
            segment.service_emetteur = metadonnees.get("service_emetteur")
            segment.chemin_minio = metadonnees.get("chemin_minio")