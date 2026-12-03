from app.schemas import RequeteRecherche


def test_requete_recherche_accepte_question():
    requete = RequeteRecherche(
        question="Quel décret parle de l'organisation du ministère ?",
        top_k=3,
        filtres={"type_acte": "Décret"}
    )

    assert requete.question.startswith("Quel décret")
    assert requete.top_k == 3
    assert requete.filtres["type_acte"] == "Décret"
