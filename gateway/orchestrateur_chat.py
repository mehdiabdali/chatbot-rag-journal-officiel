"""
Orchestration HTTP entre la gateway, le Service 5 et le Service 6.

Ce fichier ne contient aucune route FastAPI et ne communique pas avec MinIO.
"""

import httpx

try:
    from .configuration_gateway import (
        MESSAGE_QUESTION_TROP_VAGUE,
        TIMEOUT_SERVICES,
        URL_SERVICE_RECHERCHE,
        URL_SERVICE_REPONSE,
    )
    from .formatage_sources import construire_source
except ImportError:
    from configuration_gateway import (
        MESSAGE_QUESTION_TROP_VAGUE,
        TIMEOUT_SERVICES,
        URL_SERVICE_RECHERCHE,
        URL_SERVICE_REPONSE,
    )
    from formatage_sources import construire_source


class ServiceGateway:
    """
    Coordonne la correction, la recherche et la gÃ©nÃ©ration de rÃ©ponse.
    """

    def __init__(
        self,
        url_service_recherche=URL_SERVICE_RECHERCHE,
        url_service_reponse=URL_SERVICE_REPONSE,
        timeout=TIMEOUT_SERVICES,
    ):
        self.url_service_recherche = url_service_recherche.rstrip("/")
        self.url_service_reponse = url_service_reponse.rstrip("/")
        self.timeout = timeout
        self.client = None

    async def ouvrir(self):
        """CrÃ©e le client HTTP partagÃ© par les routes de la gateway."""
        if self.client is None:
            self.client = httpx.AsyncClient(
                timeout=self.timeout,
            )

    async def fermer(self):
        """Ferme proprement le client HTTP."""
        if self.client is not None:
            await self.client.aclose()
            self.client = None

    def _client(self):
        if self.client is None:
            raise RuntimeError(
                "Le client HTTP de la gateway n'est pas initialisÃ©."
            )

        return self.client

    @staticmethod
    def construire_filtres(requete):
        """
        Conserve uniquement les filtres rÃ©ellement renseignÃ©s.
        """
        filtres = {
            "type_acte": requete.type_acte,
            "numero_jo": requete.numero_jo,
            "service_emetteur": requete.service_emetteur,
            "type_document": requete.type_document,
        }

        return {
            cle: valeur
            for cle, valeur in filtres.items()
            if valeur is not None and str(valeur).strip() != ""
        }

    async def obtenir_filtres_disponibles(self):
        """Relaie GET /api/filtres du Service 5."""
        reponse = await self._client().get(
            f"{self.url_service_recherche}/api/filtres"
        )
        reponse.raise_for_status()
        return reponse.json()

    async def corriger_question(
        self,
        question,
        historique=None,
        filtres=None,
    ):
        """
        Corrige et analyse la question via Service 6.

        Une panne du correcteur ne bloque pas la recherche : la question
        originale continue dans le pipeline.
        """
        try:
            reponse = await self._client().post(
                f"{self.url_service_reponse}/api/corriger",
                json={
                    "question": question,
                    "historique": historique,
                    "filtres": filtres or None,
                },
            )
            reponse.raise_for_status()
            analyse = reponse.json()

            question_corrigee = (
                analyse.get("question_corrigee")
                or question
            )
            question_trop_vague = bool(
                analyse.get("question_trop_vague", False)
            )

            return question_corrigee, question_trop_vague

        except httpx.HTTPError as erreur:
            print(
                "Correction de la question ignorÃ©e "
                f"(erreur : {erreur})",
                flush=True,
            )
            return question, False

    async def rechercher(self, question, filtres=None, top_k=5):
        """Appelle le Service 5 et retourne ses segments."""
        reponse = await self._client().post(
            f"{self.url_service_recherche}/api/search",
            json={
                "question": question,
                "top_k": top_k,
                "filtres": filtres or None,
            },
        )
        reponse.raise_for_status()

        donnees = reponse.json()
        return donnees.get("resultats", [])

    async def generer_reponse(
        self,
        question,
        resultats,
        filtres=None,
    ):
        """
        Appelle le Service 6.

        Les filtres sont transmis mÃªme si la recherche est dÃ©jÃ  terminÃ©e :
        Service 6 les utilise pour produire un message d'absence prÃ©cis,
        par exemple pour le JO sÃ©lectionnÃ©.
        """
        reponse = await self._client().post(
            f"{self.url_service_reponse}/api/chat",
            json={
                "question": question,
                "resultats": resultats,
                "filtres": filtres or None,
            },
        )
        reponse.raise_for_status()
        return reponse.json()

    async def document_existe(self, chemin_minio):
        """
        VÃ©rifie auprÃ¨s du Service 5 que le chemin demandÃ© appartient bien
        au corpus indexÃ© avant d'interroger MinIO.
        """
        reponse = await self._client().get(
            f"{self.url_service_recherche}/api/documents/existe",
            params={"chemin_minio": chemin_minio},
        )
        reponse.raise_for_status()
        return bool(reponse.json().get("existe"))

    async def traiter_chat(self, requete):
        """ExÃ©cute tout le pipeline d'une question utilisateur."""
        filtres = self.construire_filtres(requete)

        question_corrigee, question_trop_vague = (
            await self.corriger_question(
                question=requete.question,
                historique=requete.historique,
                filtres=filtres,
            )
        )

        if question_trop_vague:
            return {
                "texte": MESSAGE_QUESTION_TROP_VAGUE,
                "sources": [],
            }

        print("Question originale :", requete.question, flush=True)
        print("Question corrigÃ©e :", question_corrigee, flush=True)
        print("Filtres envoyÃ©s au Service 5 :", filtres, flush=True)

        resultats = await self.rechercher(
            question=question_corrigee,
            filtres=filtres,
            top_k=5,
        )

        reponse_service_6 = await self.generer_reponse(
            question=question_corrigee,
            resultats=resultats,
            filtres=filtres,
        )

        sources_utilisees = (
            reponse_service_6.get("sources")
            or []
        )
        portee_generale = reponse_service_6.get(
            "portee_generale"
        )

        sources = [
            construire_source(
                sources_utilisees[0],
                portee_generale=portee_generale,
            )
        ] if sources_utilisees else []

        reponse_finale = {
            "texte": reponse_service_6.get("reponse", ""),
            "sources": sources,
        }

        if (
            question_corrigee
            and question_corrigee.strip()
            != requete.question.strip()
        ):
            reponse_finale["question_corrigee"] = (
                question_corrigee
            )

        return reponse_finale

