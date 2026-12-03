"""
Orchestrateur d'ingestion — version microservices (HTTP).

Ne fait AUCUN travail métier lui-même : il enchaîne les services par le réseau.
  Service 1 (/api/consolidate) -> Service 2 (/api/segment)
  -> Service 3 (/api/vectorize) -> Service 4 (/api/index)

- une source à la fois (texte normatif, puis annonce) ;
- pagination par dernier_id (l'id SQL du dernier document du lot) ;
- checkpoint (reprise après interruption) ;
- isolation des erreurs par document ;
- réessais sur l'étape vectorisation + indexation.
"""

import json
import logging
import os
import time
from pathlib import Path

import httpx


logger = logging.getLogger(__name__)

NB_TENTATIVES_LOT = 3

# Les sources à traiter, dans l'ordre. On les traite UNE par UNE : chaque
# source a sa propre plage d'id, donc son propre dernier_id de pagination.
TYPES_DOCUMENTS = ["texte normatif", "annonce"]


class OrchestrateurIngestion:
    """
    Chef d'orchestre du pipeline d'ingestion.

    Cette classe ne contient aucune logique métier de traitement des
    documents : elle se contente d'appeler, dans le bon ordre et pour
    chaque lot de documents, les quatre services HTTP qui font le vrai
    travail (consolidation, segmentation, vectorisation, indexation). Son
    rôle est de faire circuler les données entre ces services et de gérer
    les aspects transverses : reprise après interruption grâce au
    checkpoint, isolement des erreurs pour qu'un document fautif ne bloque
    pas tout le lot, et réessais automatiques sur les étapes les plus
    lourdes (vectorisation et indexation).
    """

    def __init__(self, urls, chemin_checkpoint="data/ingestion_checkpoint.json",
                 timeout=1800.0):
        # urls : dictionnaire donnant l'adresse de base de chacun des quatre
        # services (consolidation, segmentation, vectorisation, indexation).
        self.urls = urls
        self.timeout = timeout
        self.client = httpx.Client(timeout=timeout)

        self.chemin_checkpoint = Path(chemin_checkpoint)
        self.checkpoint = self._charger_checkpoint()

    # ------------------------------------------------------------------
    # Checkpoint
    # ------------------------------------------------------------------
    def _charger_checkpoint(self):
        """
        Relit le fichier de checkpoint sur le disque, s'il existe déjà.

        Ce fichier contient, pour chaque type de document (texte normatif,
        annonce), l'identifiant SQL du dernier document traité avec succès.
        S'il est absent ou corrompu, on repart d'un dictionnaire vide, ce
        qui revient à recommencer l'ingestion depuis le tout premier
        document de chaque source.
        """
        if self.chemin_checkpoint.exists():
            try:
                with open(self.chemin_checkpoint, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                logger.warning("Checkpoint illisible, on repart de zéro.")
                return {}
        return {}

    def _sauver_checkpoint(self):
        """
        Écrit l'état courant du checkpoint sur le disque.

        Appelée après chaque lot traité avec succès, pas après chaque
        document individuel : si le programme est interrompu en cours de
        lot, on refait tout le lot au prochain lancement, mais on ne perd
        jamais la progression des lots déjà terminés.

        Écriture atomique (fichier temporaire + remplacement) : un crash
        pendant l'écriture directe du fichier final pouvait le laisser
        tronqué/corrompu, ce que _charger_checkpoint interprète comme
        "illisible" et fait repartir de zéro — silencieusement, sans que
        personne ne s'en rende compte avant de voir toute l'ingestion
        recommencer depuis le début. os.replace() est atomique au niveau
        du système de fichiers : soit l'ancien fichier reste intact, soit
        le nouveau est complètement écrit, jamais un état intermédiaire.
        """
        self.chemin_checkpoint.parent.mkdir(parents=True, exist_ok=True)
        chemin_temporaire = self.chemin_checkpoint.with_suffix(
            self.chemin_checkpoint.suffix + ".tmp"
        )
        with open(chemin_temporaire, "w", encoding="utf-8") as f:
            json.dump(self.checkpoint, f, ensure_ascii=False, indent=2)
        os.replace(chemin_temporaire, self.chemin_checkpoint)

    # ------------------------------------------------------------------
    # Appels HTTP aux services
    # ------------------------------------------------------------------
    def _avec_retry_http(self, fonction):
        """
        Exécute fonction() (un appel HTTP) avec quelques tentatives en cas
        d'échec transitoire (coupure réseau, service qui redémarre...),
        même mécanisme que celui utilisé jusqu'ici uniquement pour
        vectorisation+indexation (voir _vectoriser_et_indexer) — étendu ici
        à TOUS les appels HTTP du pipeline (consolidation, segmentation,
        comptage compris), qui n'avaient auparavant aucun réessai : un
        hoquet réseau sur le Service 1 ou 2 faisait échouer tout le run
        immédiatement, contrairement aux étapes 3+4.
        """
        derniere_erreur = None
        for tentative in range(1, NB_TENTATIVES_LOT + 1):
            try:
                return fonction()
            except Exception as erreur:
                derniere_erreur = erreur
                logger.warning(
                    "Appel HTTP échoué (tentative %d/%d) : %s",
                    tentative, NB_TENTATIVES_LOT, erreur,
                )
                if tentative < NB_TENTATIVES_LOT:
                    time.sleep(2 * tentative)
        raise derniere_erreur

    def _poster(self, url, charge):
        """
        Envoie une requête POST à l'un des services et renvoie son JSON.

        Toutes les communications avec les services 1 à 4 passent par cette
        méthode commune. raise_for_status() fait remonter une exception dès
        que le service répond avec un code d'erreur HTTP, ce qui permet aux
        méthodes appelantes de détecter facilement un échec.
        """
        def appel():
            reponse = self.client.post(url, json=charge)
            reponse.raise_for_status()
            return reponse.json()

        return self._avec_retry_http(appel)

    def _compter(self, type_document):
        """
        Demande au Service 1 le nombre réel de documents disponibles en base
        pour cette source (COUNT/MIN/MAX), indépendamment du checkpoint.

        Sert de vérité de référence pour détecter un trou d'ingestion (voir
        ingerer_source) : contrairement au checkpoint, qui ne fait que
        mémoriser un dernier id sans le vérifier, ce comptage interroge la
        base SQL directement à chaque run.
        """
        def appel():
            reponse = self.client.get(
                f"{self.urls['consolidation']}/api/count",
                params={"type_document": type_document},
            )
            reponse.raise_for_status()
            return reponse.json()

        return self._avec_retry_http(appel)

    def _consolider(self, type_document, dernier_id):
        """
        Demande au Service 1 le prochain lot de documents à traiter.

        dernier_id correspond à l'identifiant SQL du dernier document déjà
        consolidé pour ce type de document : le Service 1 s'en sert pour
        reprendre la lecture juste après, sans revenir sur des documents
        déjà ingérés.
        """
        return self._poster(
            f"{self.urls['consolidation']}/api/consolidate",
            {"type_document": type_document, "dernier_id": dernier_id},
        )

    def _segmenter(self, document):
        """Demande au Service 2 de découper un document en segments/chunks."""
        return self._poster(
            f"{self.urls['segmentation']}/api/segment",
            {"document": document},
        )

    def _vectoriser(self, segments):
        """Demande au Service 3 de calculer les embeddings des segments fournis."""
        return self._poster(
            f"{self.urls['vectorisation']}/api/vectorize",
            {"segments": segments},
        )

    def _indexer(self, segments):
        """Demande au Service 4 d'enregistrer les segments vectorisés dans Qdrant."""
        return self._poster(
            f"{self.urls['indexation']}/api/index",
            {"segments": segments},
        )

    def _vectoriser_et_indexer(self, segments):
        """
        Enchaîne la vectorisation et l'indexation d'un lot de segments.

        _vectoriser et _indexer passent chacun par _poster, qui réessaie
        déjà automatiquement en cas d'échec transitoire (voir
        _avec_retry_http) — pas besoin de reteter les deux ensemble ici.
        Réessayer chaque appel individuellement plutôt que la paire est
        même préférable : si la vectorisation réussit mais que
        l'indexation échoue, on ne relance que l'indexation, sans
        recalculer inutilement les embeddings déjà obtenus.
        """
        rep_vec = self._vectoriser(segments)
        segments_vectorises = rep_vec.get("segments", [])
        rep_idx = self._indexer(segments_vectorises)
        return rep_idx.get("nombre_segments_indexés", len(segments_vectorises))

    # ------------------------------------------------------------------
    # Ingestion d'une source complète
    # ------------------------------------------------------------------
    def ingerer_source(self, type_document):
        """
        Ingère une source complète (un type de document) jusqu'à épuisement.

        Une source correspond à une catégorie de documents dans la base SQL
        source, par exemple "texte normatif" ou "annonce". La méthode
        boucle indéfiniment par lots successifs, en avançant dernier_id à
        chaque lot, jusqu'à ce que le Service 1 ne renvoie plus aucun
        document : cela signifie que toute la source a été parcourue.

        Pour chaque lot, le déroulement est le suivant :
            1. le Service 1 renvoie un lot de documents consolidés ;
            2. chaque document du lot est segmenté individuellement, et un
               document qui échoue à cette étape est simplement ignoré
               plutôt que de faire échouer tout le lot ;
            3. l'ensemble des segments obtenus est vectorisé puis indexé
               dans Qdrant en une seule fois ;
            4. le checkpoint n'est mis à jour qu'une fois le lot terminé
               avec succès, pour garantir qu'on ne perd jamais la trace
               d'un lot partiellement traité.
        """
        logger.info("=== Ingestion de la source '%s' ===", type_document)

        # On repart du dernier identifiant connu pour cette source, s'il y
        # en a un dans le checkpoint : cela permet de reprendre l'ingestion
        # exactement là où elle s'était arrêtée précédemment.
        dernier_id = self.checkpoint.get(type_document)
        dernier_id_depart = dernier_id
        total_documents = 0
        total_segments = 0
        ignores = []

        # Vérité de référence côté base SQL, indépendante du checkpoint : sert
        # à repérer un trou de couverture en fin de run (voir plus bas).
        # Incident vécu : un checkpoint resté sur une valeur d'un run
        # précédent contre une autre base a fait sauter silencieusement
        # ~1650 documents en début de plage, sans qu'aucune erreur ne
        # remonte — l'ingestion s'est juste terminée "avec succès".
        try:
            comptage_source = self._compter(type_document)
            logger.info(
                "Référence base SQL pour '%s' : %s document(s), id %s à %s",
                type_document, comptage_source.get("total"),
                comptage_source.get("id_min"), comptage_source.get("id_max"),
            )
        except Exception as erreur:
            comptage_source = None
            logger.warning(
                "Impossible de récupérer le comptage de référence pour '%s' : %s",
                type_document, erreur,
            )

        if dernier_id_depart:
            logger.warning(
                "Reprise de l'ingestion de '%s' à partir d'un checkpoint "
                "existant (dernier_id=%s) : les documents d'id <= %s ne "
                "seront PAS relus. Si ce run est censé être une ingestion "
                "complète (premier déploiement, ou reprise après changement "
                "de base source), vérifie que ce checkpoint correspond bien "
                "à un run précédent contre LA MÊME base — sinon, remets-le à "
                "0 avant de relancer.",
                type_document, dernier_id_depart, dernier_id_depart,
            )

        while True:
            # 1) Service 1 : récupère le prochain lot de documents consolidés.
            rep1 = self._consolider(type_document, dernier_id)
            documents = rep1.get("documents", [])
            if not documents:
                # Lot vide : il n'y a plus aucun document à traiter pour
                # cette source, l'ingestion de cette source est terminée.
                break

            # 2) Service 2 : segmentation, document par document. On isole
            # chaque appel dans son propre bloc try/except : un document mal
            # formé ne doit jamais empêcher les autres documents du même lot
            # d'être traités normalement.
            segments_du_lot = []
            for document in documents:
                id_source = document.get("id_source")
                # On avance toujours dernier_id, même si le document échoue
                # à la segmentation : sinon, l'ingestion resterait bloquée
                # indéfiniment sur le même document fautif à chaque relance.
                dernier_id = id_source

                try:
                    rep2 = self._segmenter(document)
                    segments_du_lot.extend(rep2.get("segments", []))
                    total_documents += 1
                except Exception as erreur:
                    ignores.append(id_source)
                    logger.warning(
                        "Document ignoré (source '%s', id=%s) : %s",
                        type_document, id_source, erreur,
                    )

            # 3+4) Vectorisation + indexation de tous les segments du lot en
            # une seule fois, plutôt que document par document, pour réduire
            # le nombre d'appels HTTP et profiter d'un traitement par lot
            # plus efficace côté Service 3.
            if segments_du_lot:
                nb = self._vectoriser_et_indexer(segments_du_lot)
                total_segments += nb

            # 5) Le checkpoint n'est sauvegardé qu'après qu'un lot entier a
            # été traité avec succès (segmentation, vectorisation et
            # indexation comprises). Si l'ingestion est interrompue avant
            # cette ligne, le lot entier sera simplement retraité au
            # prochain lancement.
            self.checkpoint[type_document] = dernier_id
            self._sauver_checkpoint()

            logger.info(
                "Lot traité : %d documents, %d segments indexés, "
                "%d ignorés (dernier id = %s)",
                total_documents, total_segments, len(ignores), dernier_id,
            )

        logger.info(
            "=== Source '%s' terminée : %d documents, %d segments, %d ignorés ===",
            type_document, total_documents, total_segments, len(ignores),
        )

        # Vérification de complétude : uniquement pertinente pour un run
        # parti de zéro (dernier_id_depart vide). Si on a repris un
        # checkpoint existant, total_documents ne compte que les documents
        # traités PENDANT ce run, pas ceux d'un run précédent — la
        # comparaison donnerait un faux positif.
        if comptage_source is not None and not dernier_id_depart:
            total_attendu = comptage_source.get("total") or 0
            total_traite = total_documents + len(ignores)

            if total_traite != total_attendu:
                logger.error(
                    "INCOHÉRENCE DE COUVERTURE pour '%s' : %d document(s) "
                    "traités (dont %d ignoré(s)) mais %d attendu(s) en base "
                    "— %d document(s) potentiellement absent(s) de l'index. "
                    "Vérifie le checkpoint (data/ingestion_checkpoint.json) "
                    "et relance l'ingestion de cette source si besoin.",
                    type_document, total_traite, len(ignores), total_attendu,
                    total_attendu - total_traite,
                )
            else:
                logger.info(
                    "Couverture complète confirmée pour '%s' : %d document(s) "
                    "traités = %d attendu(s) en base.",
                    type_document, total_traite, total_attendu,
                )

        return total_documents, total_segments, ignores

    def ingerer_tout(self):
        """
        Point d'entrée principal : ingère toutes les sources l'une après
        l'autre, puis affiche et enregistre un bilan global.

        Les sources sont traitées séquentiellement (voir TYPES_DOCUMENTS)
        car chacune a sa propre plage d'identifiants SQL et donc son propre
        avancement dans le checkpoint : il n'y a pas d'intérêt à les
        entrelacer, et les traiter une par une simplifie le suivi des
        journaux pendant l'ingestion.
        """
        total_docs = 0
        total_seg = 0
        ids_ignores = {}

        # try/finally : si une source échoue définitivement (exception
        # propagée depuis ingerer_source, ex. Service 1/2 indisponible
        # après épuisement des réessais), les documents ignorés déjà
        # collectés pour une source précédente traitée avec succès dans ce
        # même run étaient auparavant perdus (le bloc d'écriture plus bas
        # n'était jamais atteint). Écrits ici dans tous les cas, y compris
        # sur échec.
        try:
            for type_document in TYPES_DOCUMENTS:
                d, s, ignores = self.ingerer_source(type_document)
                total_docs += d
                total_seg += s
                if ignores:
                    ids_ignores[type_document] = ignores
        finally:
            # Écrase le fichier avec l'état de CE run uniquement (pas de
            # fusion avec un run précédent) : un document ignoré la
            # dernière fois mais corrigé/traité avec succès cette fois ne
            # doit plus apparaître — le fichier reflète toujours l'état le
            # plus à jour, pas un historique cumulatif.
            if ids_ignores:
                with open("documents_ignores.json", "w", encoding="utf-8") as f:
                    json.dump(ids_ignores, f, ensure_ascii=False, indent=2)
                total_ignores = sum(len(v) for v in ids_ignores.values())
                logger.warning("%d document(s) ignoré(s) (voir documents_ignores.json)",
                               total_ignores)

        logger.info("--- Ingestion terminée ---")
        logger.info("Documents traités : %d", total_docs)
        logger.info("Segments indexés  : %d", total_seg)
        if not ids_ignores:
            logger.info("Aucun document ignoré.")

        return {
            "total_documents": total_docs,
            "total_segments": total_seg,
            "ids_ignores": ids_ignores,
        }
