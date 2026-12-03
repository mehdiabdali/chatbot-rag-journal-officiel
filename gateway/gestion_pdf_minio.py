"""
AccÃ¨s aux PDF stockÃ©s dans MinIO.

Ce fichier gÃ¨re :
- la connexion MinIO ;
- les requÃªtes HTTP Range ;
- la fermeture propre des flux rÃ©seau ;
- la construction de StreamingResponse.
"""

import re

import urllib3
from fastapi import HTTPException
from fastapi.responses import StreamingResponse
from minio import Minio
from minio.error import S3Error

try:
    from .configuration_gateway import (
        MINIO_ACCESS_KEY,
        MINIO_BUCKET,
        MINIO_ENDPOINT,
        MINIO_SECRET_KEY,
        MINIO_SECURE,
        MINIO_VERIFY_TLS,
    )
except ImportError:
    from configuration_gateway import (
        MINIO_ACCESS_KEY,
        MINIO_BUCKET,
        MINIO_ENDPOINT,
        MINIO_SECRET_KEY,
        MINIO_SECURE,
        MINIO_VERIFY_TLS,
    )


class ServiceDocuments:
    """Sert les documents PDF stockÃ©s dans MinIO."""

    def __init__(self):
        if not MINIO_ENDPOINT:
            raise RuntimeError(
                "La variable MINIO_ENDPOINT est obligatoire."
            )

        if MINIO_SECURE and not MINIO_VERIFY_TLS:
            urllib3.disable_warnings(
                urllib3.exceptions.InsecureRequestWarning
            )
            client_http = urllib3.PoolManager(
                cert_reqs="CERT_NONE",
                assert_hostname=False,
            )
        else:
            client_http = urllib3.PoolManager()

        self.client = Minio(
            MINIO_ENDPOINT,
            access_key=MINIO_ACCESS_KEY,
            secret_key=MINIO_SECRET_KEY,
            secure=MINIO_SECURE,
            http_client=client_http,
        )
        self.bucket = MINIO_BUCKET

    @staticmethod
    def _iterer_flux(reponse):
        """
        Diffuse le fichier puis ferme toujours la connexion MinIO.
        """
        try:
            yield from reponse.stream(amt=65536)
        finally:
            try:
                reponse.close()
            finally:
                if hasattr(reponse, "release_conn"):
                    reponse.release_conn()

    @staticmethod
    def _analyser_range(range_demande, taille_totale):
        """
        Analyse une plage HTTP simple.

        Formats acceptÃ©s :
        - bytes=100-200
        - bytes=100-
        - bytes=-500

        Les plages multiples ne sont pas prises en charge.
        """
        if not range_demande:
            return None

        if "," in range_demande:
            raise HTTPException(
                status_code=416,
                detail="Les plages multiples ne sont pas prises en charge.",
                headers={
                    "Content-Range": f"bytes */{taille_totale}",
                },
            )

        correspondance = re.fullmatch(
            r"bytes=(\d*)-(\d*)",
            range_demande.strip(),
            flags=re.IGNORECASE,
        )

        if not correspondance:
            raise HTTPException(
                status_code=416,
                detail="En-tÃªte Range invalide.",
                headers={
                    "Content-Range": f"bytes */{taille_totale}",
                },
            )

        debut_texte, fin_texte = correspondance.groups()

        if debut_texte == "" and fin_texte == "":
            raise HTTPException(
                status_code=416,
                detail="En-tÃªte Range vide.",
                headers={
                    "Content-Range": f"bytes */{taille_totale}",
                },
            )

        if debut_texte == "":
            longueur_suffixe = int(fin_texte)

            if longueur_suffixe <= 0:
                raise HTTPException(
                    status_code=416,
                    detail="Longueur de suffixe invalide.",
                    headers={
                        "Content-Range": f"bytes */{taille_totale}",
                    },
                )

            longueur_suffixe = min(
                longueur_suffixe,
                taille_totale,
            )
            debut = taille_totale - longueur_suffixe
            fin = taille_totale - 1
        else:
            debut = int(debut_texte)
            fin = (
                int(fin_texte)
                if fin_texte
                else taille_totale - 1
            )

        if (
            taille_totale <= 0
            or debut < 0
            or debut >= taille_totale
            or fin < debut
        ):
            raise HTTPException(
                status_code=416,
                detail="Plage demandÃ©e hors du fichier.",
                headers={
                    "Content-Range": f"bytes */{taille_totale}",
                },
            )

        fin = min(
            fin,
            taille_totale - 1,
        )

        return debut, fin

    def servir_pdf(self, chemin_objet, range_demande=None):
        """Construit la rÃ©ponse HTTP permettant de lire un PDF."""
        try:
            informations = self.client.stat_object(
                bucket_name=self.bucket,
                object_name=chemin_objet,
            )
            taille_totale = informations.size

            plage = self._analyser_range(
                range_demande,
                taille_totale,
            )

            if plage is None:
                reponse = self.client.get_object(
                    bucket_name=self.bucket,
                    object_name=chemin_objet,
                )

                return StreamingResponse(
                    self._iterer_flux(reponse),
                    media_type="application/pdf",
                    headers={
                        "Content-Disposition": "inline",
                        "Content-Length": str(taille_totale),
                        "Accept-Ranges": "bytes",
                    },
                )

            debut, fin = plage
            longueur = fin - debut + 1

            reponse = self.client.get_object(
                bucket_name=self.bucket,
                object_name=chemin_objet,
                offset=debut,
                length=longueur,
            )

            return StreamingResponse(
                self._iterer_flux(reponse),
                status_code=206,
                media_type="application/pdf",
                headers={
                    "Content-Disposition": "inline",
                    "Content-Range": (
                        f"bytes {debut}-{fin}/{taille_totale}"
                    ),
                    "Content-Length": str(longueur),
                    "Accept-Ranges": "bytes",
                },
            )

        except HTTPException:
            raise

        except S3Error as erreur:
            if erreur.code in {
                "NoSuchKey",
                "NoSuchObject",
                "NoSuchBucket",
            }:
                raise HTTPException(
                    status_code=404,
                    detail="PDF non disponible pour ce document.",
                )

            raise HTTPException(
                status_code=502,
                detail=f"Erreur MinIO : {erreur}",
            )

