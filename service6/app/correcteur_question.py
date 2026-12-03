"""
Service 6 - correcteur_question.py

Corrige l'orthographe/les accents d'une question AVANT la recherche,
reformule les questions de suivi avec l'historique et détecte si la
question reste trop vague.

La construction du prompt et du bloc d'historique est déléguée au fichier
prompt_correcteur_question.py afin de garder cette classe plus courte.
"""

import json
import re

try:
    from .prompt_correcteur_question import (
        construire_instructions,
        construire_message_utilisateur,
    )
except ImportError:
    from prompt_correcteur_question import (
        construire_instructions,
        construire_message_utilisateur,
    )


class CorrecteurQuestion:
    """
    Appelle le LLM pour corriger, reformuler et analyser une question avant
    son envoi au Service 5.
    """

    def __init__(self, client, modele):
        """
        client : instance Groq configurée, ou None si aucune clé API
                 n'est disponible.

        modele : nom du modèle Groq utilisé.
        """
        self.client = client
        self.modele = modele

    def formater_resultat(
        self,
        question_corrigee,
        question_trop_vague,
        retourner_analyse,
    ):
        """
        Conserve la compatibilité avec l'ancien fonctionnement.

        retourner_analyse=False :
            renvoie uniquement la question corrigée.

        retourner_analyse=True :
            renvoie un dictionnaire contenant la question corrigée et le
            booléen question_trop_vague.
        """
        if retourner_analyse:
            return {
                "question_corrigee": question_corrigee,
                "question_trop_vague": question_trop_vague,
            }

        return question_corrigee

    def extraire_analyse_json(
        self,
        contenu_reponse,
        question_originale,
    ):
        """
        Lit et valide le JSON renvoyé par le LLM.

        Le prompt demande du JSON brut, mais certains modèles ajoutent parfois
        des balises Markdown ```json. Elles sont retirées avant le décodage.

        Une exception est levée si le JSON est invalide.
        La méthode corriger() utilisera alors son comportement de secours.
        """
        contenu = (contenu_reponse or "").strip()

        if contenu.startswith("```"):
            contenu = re.sub(
                r"^```(?:json)?\s*",
                "",
                contenu,
                flags=re.IGNORECASE,
            )

            contenu = re.sub(
                r"\s*```$",
                "",
                contenu,
            )

        analyse = json.loads(contenu)

        if not isinstance(analyse, dict):
            raise ValueError(
                "La réponse JSON du correcteur doit être un objet."
            )

        question_corrigee = analyse.get(
            "question_corrigee"
        )

        if (
            not isinstance(question_corrigee, str)
            or not question_corrigee.strip()
        ):
            question_corrigee = question_originale

        question_trop_vague = analyse.get(
            "question_trop_vague",
            False,
        )

        if not isinstance(question_trop_vague, bool):
            raise ValueError(
                "question_trop_vague doit être un booléen."
            )

        return (
            question_corrigee.strip(),
            question_trop_vague,
        )

    def corriger(
        self,
        question,
        historique=None,
        retourner_analyse=False,
    ):
        """
        Corrige et reformule une question avant la recherche.

        Le LLM reçoit :
        - la question actuelle ;
        - les derniers tours de l'historique ;
        - les règles permettant de décider si la question est trop vague.

        Le LLM renvoie :
        - question_corrigee ;
        - question_trop_vague.

        Python ne décide pas lui-même si la question est vague.
        Il vérifie uniquement que le JSON du LLM est valide.

        Ne bloque jamais :
        - si Groq n'est pas configuré ;
        - si l'appel échoue ;
        - si le JSON est invalide ;
        - si la reformulation est anormalement longue ;

        la question originale est renvoyée avec question_trop_vague=False.
        """
        if question is None or question.strip() == "":
            return self.formater_resultat(
                question_corrigee=question,
                question_trop_vague=False,
                retourner_analyse=retourner_analyse,
            )

        # Sans client Groq, le service conserve son ancien comportement :
        # il laisse passer la question originale vers la recherche.
        if self.client is None:
            return self.formater_resultat(
                question_corrigee=question,
                question_trop_vague=False,
                retourner_analyse=retourner_analyse,
            )

        instructions = construire_instructions()

        message_utilisateur = construire_message_utilisateur(
            question=question,
            historique=historique,
        )

        messages = [
            {
                "role": "system",
                "content": instructions,
            },
            {
                "role": "user",
                "content": message_utilisateur,
            },
        ]

        try:
            completion = self.client.chat.completions.create(
                model=self.modele,
                messages=messages,
                temperature=0,
                max_tokens=200,
            )

            contenu_reponse = (
                completion.choices[0].message.content
            )

            if contenu_reponse and contenu_reponse.strip():
                try:
                    (
                        question_corrigee,
                        question_trop_vague,
                    ) = self.extraire_analyse_json(
                        contenu_reponse=contenu_reponse,
                        question_originale=question,
                    )

                except (
                    json.JSONDecodeError,
                    TypeError,
                    ValueError,
                ) as erreur_json:
                    print(
                        "Réponse JSON invalide du correcteur :",
                        erreur_json,
                        "| contenu reçu :",
                        contenu_reponse,
                    )

                    return self.formater_resultat(
                        question_corrigee=question,
                        question_trop_vague=False,
                        retourner_analyse=retourner_analyse,
                    )

                # Une correction orthographique ne doit pas produire une
                # question anormalement longue.
                #
                # Avec un historique, la reformulation peut être plus longue
                # car elle réintroduit un sujet ou un numéro de document.
                if historique:
                    longueur_max_acceptable = max(
                        300,
                        len(question) * 6,
                    )

                else:
                    longueur_max_acceptable = (
                        len(question) * 2 + 20
                    )

                if (
                    len(question_corrigee)
                    <= longueur_max_acceptable
                ):
                    return self.formater_resultat(
                        question_corrigee=question_corrigee,
                        question_trop_vague=question_trop_vague,
                        retourner_analyse=retourner_analyse,
                    )

                print(
                    "Correction rejetée "
                    "(trop longue par rapport à l'original) :",
                    question_corrigee[:100],
                    "...",
                )

        except Exception as erreur:
            print(
                "Erreur pendant la correction de la question :",
                erreur,
            )

        # Comportement de secours :
        # ne jamais bloquer la recherche si Groq échoue.
        return self.formater_resultat(
            question_corrigee=question,
            question_trop_vague=False,
            retourner_analyse=retourner_analyse,
        )