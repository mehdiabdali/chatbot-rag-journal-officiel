from app.schemas import RequeteIndexation


def test_requete_indexation_accepte_segments():
    requete = RequeteIndexation(
        segments=[
            {
                "chunk_id": "test_chunk_1",
                "document_id": "document_test",
                "texte": "Ceci est un segment de test.",
                "embedding": [0.1, 0.2, 0.3]
            }
        ]
    )

    assert len(requete.segments) == 1
    assert requete.segments[0]["chunk_id"] == "test_chunk_1"
