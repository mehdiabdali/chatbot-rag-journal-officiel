from app.schemas import RequeteChat


def test_requete_chat_accepte_question_et_resultats():
    requete = RequeteChat(
        question="Que dit le document ?",
        resultats=[
            {
                "titre_document": "Document test",
                "texte": "Ceci est un extrait de test.",
                "score": 0.85
            }
        ]
    )

    assert requete.question == "Que dit le document ?"
    assert len(requete.resultats) == 1
    assert requete.resultats[0]["score"] == 0.85
