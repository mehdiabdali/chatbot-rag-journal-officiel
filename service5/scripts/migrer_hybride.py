"""
Migration expérimentale (branche test/recherche-hybride-bm25-sparse) :
copie tous les points de la collection Qdrant `jo_segments` vers une
nouvelle collection `jo_segments_hybride`, en ajoutant à chaque point un
vecteur sparse BM25 (calculé via fastembed, modèle Qdrant/bm25, avec le
modifier Modifier.IDF côté Qdrant pour que la pondération IDF soit
recalculée sur les vraies statistiques de CE corpus, pas sur un corpus
générique).

Ne touche JAMAIS à `jo_segments` (source, lecture seule) : entièrement
réversible, il suffit de ne pas basculer COLLECTION_QDRANT dessus, ou de
supprimer `jo_segments_hybride` pour tout annuler.

Le vecteur dense existant de chaque point est copié tel quel (pas de
recalcul, pas de rappel au modèle d'embedding) — seul le vecteur sparse est
calculé, à partir du même texte que celui utilisé à l'embedding dense
(titre + section + texte du chunk, voir contexte_embedding côté payload).

Usage (depuis /app dans le conteneur service-5-recherche) :
    python -m scripts.migrer_hybride              # migration complète
    python -m scripts.migrer_hybride --limite 20   # test sur 20 points seulement
"""

import argparse

from fastembed import SparseTextEmbedding
from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    Modifier,
    PointStruct,
    SparseIndexParams,
    SparseVector,
    SparseVectorParams,
    VectorParams,
)

from config import QDRANT_HOST, QDRANT_PORT, COLLECTION_QDRANT

COLLECTION_SOURCE = COLLECTION_QDRANT
COLLECTION_CIBLE = f"{COLLECTION_QDRANT}_hybride"
NOM_VECTEUR_SPARSE = "texte_sparse"
TAILLE_LOT = 256


def creer_collection_cible_si_absente(client, dimension_dense):
    if client.collection_exists(COLLECTION_CIBLE):
        print(f"Collection {COLLECTION_CIBLE} déjà présente, pas de recréation.")
        return

    client.create_collection(
        collection_name=COLLECTION_CIBLE,
        vectors_config=VectorParams(size=dimension_dense, distance=Distance.COSINE),
        sparse_vectors_config={
            NOM_VECTEUR_SPARSE: SparseVectorParams(
                index=SparseIndexParams(on_disk=False),
                modifier=Modifier.IDF,
            )
        },
    )
    print(f"Collection {COLLECTION_CIBLE} créée (dense {dimension_dense} dims + sparse IDF).")


def construire_texte_pour_sparse(payload):
    """
    Même texte que celui utilisé à l'embedding dense côté Service 3
    (contexte_embedding = titre + section, suivi du texte du chunk) — voir
    Backend/service-3-vectorisation/app/vectorisation_document.py:177-190.
    """
    contexte = (payload or {}).get("contexte_embedding") or ""
    texte = (payload or {}).get("texte") or ""
    return f"{contexte}\n\n{texte}" if contexte else texte


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--limite", type=int, default=None,
        help="Ne migrer que les N premiers points (pour tester avant la migration complète)."
    )
    args = parser.parse_args()

    client = QdrantClient(host=QDRANT_HOST, port=QDRANT_PORT)

    if not client.collection_exists(COLLECTION_SOURCE):
        raise SystemExit(f"Collection source introuvable : {COLLECTION_SOURCE}")

    info_source = client.get_collection(COLLECTION_SOURCE)

    # COLLECTION_SOURCE vient de COLLECTION_QDRANT (config.py), qui pointe
    # maintenant vers jo_segments_hybride par défaut en prod (migration déjà
    # faite le 2026-07-15) : sans ce contrôle, relancer ce script migrerait
    # silencieusement jo_segments_hybride vers jo_segments_hybride_hybride
    # au lieu d'échouer avec un message clair.
    sparse_deja_present = bool(
        (info_source.config.params.sparse_vectors or {}).get(NOM_VECTEUR_SPARSE)
    )
    if sparse_deja_present:
        raise SystemExit(
            f"{COLLECTION_SOURCE} a déjà un vecteur sparse '{NOM_VECTEUR_SPARSE}' — "
            f"c'est déjà une collection migrée, pas la collection d'origine. "
            f"COLLECTION_QDRANT pointe probablement déjà vers la collection hybride ; "
            f"pointe-le vers la collection à migrer avant de relancer ce script."
        )

    dimension_dense = info_source.config.params.vectors.size
    total_points = client.count(COLLECTION_SOURCE).count
    print(f"Source : {COLLECTION_SOURCE} ({total_points} points, dense {dimension_dense} dims)")

    creer_collection_cible_si_absente(client, dimension_dense)

    print("Chargement du modèle sparse BM25 (fastembed, Qdrant/bm25, français)...")
    modele_sparse = SparseTextEmbedding(model_name="Qdrant/bm25", language="french")

    nb_migres = 0
    offset = None

    while True:
        points, offset = client.scroll(
            collection_name=COLLECTION_SOURCE,
            limit=TAILLE_LOT,
            offset=offset,
            with_payload=True,
            with_vectors=True,
        )
        if not points:
            break

        textes = [construire_texte_pour_sparse(p.payload) for p in points]
        vecteurs_sparse = list(modele_sparse.embed(textes))

        points_a_upsert = []
        for point, vecteur_sparse in zip(points, vecteurs_sparse):
            points_a_upsert.append(
                PointStruct(
                    id=point.id,
                    payload=point.payload,
                    vector={
                        "": point.vector,
                        NOM_VECTEUR_SPARSE: SparseVector(
                            indices=vecteur_sparse.indices.tolist(),
                            values=vecteur_sparse.values.tolist(),
                        ),
                    },
                )
            )

        client.upsert(collection_name=COLLECTION_CIBLE, points=points_a_upsert)
        nb_migres += len(points_a_upsert)
        print(f"  {nb_migres}/{total_points if args.limite is None else min(total_points, args.limite)} migrés...", flush=True)

        if args.limite is not None and nb_migres >= args.limite:
            break
        if offset is None:
            break

    print(f"\nMigration terminée : {nb_migres} points dans {COLLECTION_CIBLE}.")
    print(f"jo_segments (source) n'a pas été modifié.")


if __name__ == "__main__":
    main()
