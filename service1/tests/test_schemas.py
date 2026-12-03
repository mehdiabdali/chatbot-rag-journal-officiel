from app.schemas import RequeteConsolidation


def test_requete_consolidation_accepte_type_document():
    requete = RequeteConsolidation(
        type_document="texte normatif",
        dernier_id=10
    )

    assert requete.type_document == "texte normatif"
    assert requete.dernier_id == 10
