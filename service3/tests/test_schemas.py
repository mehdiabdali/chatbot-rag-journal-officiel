from app.schemas import RequeteVectorisation


def test_requete_vectorisation_accepte_segments():
    requete = RequeteVectorisation(
        segments=[
            {
                "chunk_id": "test_chunk_1",
                "texte": "Ceci est un segment de test."
            }
        ]
    )

    assert len(requete.segments) == 1
    assert requete.segments[0]["chunk_id"] == "test_chunk_1"
