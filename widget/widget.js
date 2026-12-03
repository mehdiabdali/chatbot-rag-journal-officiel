// Logique du widget chatbot : bulle flottante, panneau de chat, filtres,
// rendu markdown minimal, sources cliquables.
// Autonome (pas de dépendance externe), pensé pour être embarqué sur
// n'importe quelle page tierce à côté de son propre style (voir index.html).
//
// Intégration : <link rel="stylesheet" href=".../widget.css"> puis
// <script src=".../widget.js" data-api-base="https://url-de-la-gateway"></script>
// juste avant </body> — le widget construit lui-même son propre HTML (voir
// MARKUP_WIDGET ci-dessous), la page hôte n'a rien d'autre à fournir.
// data-api-base est nécessaire dès que le widget est servi ailleurs qu'en
// local : sans lui, les appels iraient vers le localhost du visiteur, pas
// vers la vraie gateway (voir repli sur URL_GATEWAY_BASE plus bas).
(function () {
  // Capturé tout de suite : document.currentScript ne vaut plus rien une
  // fois qu'on est sorti de l'exécution synchrone de ce <script> (après un
  // await ou dans un .then(), il redevient null).
  const scriptCourant = document.currentScript;
  // Base pour résoudre les assets pdfjs (pdfjs/web/viewer.html) en absolu.
  // Sans ça, une fois le widget embarqué sur un site tiers, ce chemin
  // relatif se résoudrait par rapport à la page hôte (qui n'a pas de dossier
  // pdfjs/) plutôt que par rapport à l'endroit où widget.js est réellement
  // servi — voir usage dans ouvrirPdfEtChercher plus bas.
  const URL_SCRIPT_WIDGET = (scriptCourant && scriptCourant.src) || window.location.href;
  // Injecté tel quel dans le DOM au chargement (voir document.body.insertAdjacentHTML
  // plus bas) : la page hôte n'a donc plus besoin d'embarquer ce bloc dans
  // son propre HTML, un simple <script> suffit à poser le widget.
  const MARKUP_WIDGET =
    '<button id="bulle-chatbot" aria-label="Ouvrir le chatbot">' +
      '<svg class="icone-bulle" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">' +
        '<path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>' +
        '<line x1="7.5" y1="9.5" x2="16.5" y2="9.5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>' +
        '<line x1="7.5" y1="13.5" x2="13" y2="13.5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>' +
      '</svg>' +
    '</button>' +
    '<div id="panneau-chatbot">' +
      '<div class="chatbot-entete">' +
        '<span>Assistant Journal Officiel</span>' +
        '<div class="chatbot-entete-actions">' +
          '<button id="nouvelle-discussion" title="Nouvelle discussion" aria-label="Nouvelle discussion">' +
            '<svg class="icone-nouvelle-discussion" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">' +
              '<polyline points="1 4 1 10 7 10" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>' +
              '<path d="M3.51 15a9 9 0 1 0 2.13-9.36L1 10" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>' +
            '</svg>' +
          '</button>' +
          '<button id="fermer-chatbot" title="Fermer" aria-label="Fermer">✕</button>' +
        '</div>' +
      '</div>' +
      '<div class="chatbot-messages" id="chatbot-messages"></div>' +
      '<button class="chatbot-filtres-bascule" id="filtres-bascule">' +
        '<span id="filtres-bascule-texte">▾ Filtres</span>' +
        '<span class="badge-filtres" id="badge-filtres" hidden>0</span>' +
      '</button>' +
      '<div class="chatbot-filtres" id="chatbot-filtres">' +
        '<div class="filtre-champ-groupe">' +
          '<div class="champ-filtre-conteneur">' +
            '<input type="text" id="filtre-numero-jo" list="liste-numeros-jo" placeholder="Numéro de JO" autocomplete="off" />' +
            '<datalist id="liste-numeros-jo"></datalist>' +
            '<button type="button" class="effacer-filtre" data-cible="filtre-numero-jo" title="Effacer le filtre" hidden>✕</button>' +
          '</div>' +
          '<div class="message-erreur-filtre" id="erreur-numero-jo" hidden>Ce numéro de JO n\'existe pas.</div>' +
        '</div>' +
      '</div>' +
      '<div class="chatbot-saisie">' +
        '<input type="text" id="chatbot-saisie-texte" placeholder="Posez votre question..." />' +
        '<button id="chatbot-envoyer">Envoyer</button>' +
      '</div>' +
    '</div>';

  // "Type d'acte" et "Type de document" ont été retirés du markup (demande
  // explicite, voir historique) : filtreTypeActe/filtreTypeDocument valent
  // donc toujours null ci-dessous. Gardés dans le code (plutôt que
  // supprimés) car le reste du fichier les traite déjà comme optionnels
  // (voir .filter(Boolean) etc.), pour pouvoir les réintroduire dans
  // MARKUP_WIDGET sans toucher au reste de la logique.

  document.body.insertAdjacentHTML('beforeend', MARKUP_WIDGET);

  // URL de la gateway RAG (voir Backend/gateway/main.py), fournie par la
  // page hôte via data-api-base sur la balise <script> (voir en-tête du
  // fichier). Repli sur localhost si l'attribut est absent, pour que la
  // page de démo (index.html) continue de fonctionner sans rien configurer.
  const URL_GATEWAY_BASE =
    (scriptCourant && scriptCourant.dataset.apiBase && scriptCourant.dataset.apiBase.trim())
    || 'http://localhost:8000';
  const URL_CHAT = URL_GATEWAY_BASE + '/api/chat';
  const URL_FILTRES = URL_GATEWAY_BASE + '/api/filtres';
  const MESSAGE_ACCUEIL = 'Bonjour ! Posez vos questions sur le Journal Officiel.';

  const bulle = document.getElementById('bulle-chatbot');
  const panneau = document.getElementById('panneau-chatbot');
  const boutonFermer = document.getElementById('fermer-chatbot');
  const boutonNouvelleDiscussion = document.getElementById('nouvelle-discussion');
  const zoneMessages = document.getElementById('chatbot-messages');
  const champSaisie = document.getElementById('chatbot-saisie-texte');
  const boutonEnvoyer = document.getElementById('chatbot-envoyer');

  const boutonFiltresBascule = document.getElementById('filtres-bascule');
  const texteFiltresBascule = document.getElementById('filtres-bascule-texte');
  const badgeFiltres = document.getElementById('badge-filtres');
  const panneauFiltres = document.getElementById('chatbot-filtres');
  // "Type d'acte" et "Type de document" sont retirés pour l'instant de
  // MARKUP_WIDGET (demande explicite, voir plus haut) : getElementById
  // renvoie donc null pour ces deux-là. Le .filter(Boolean) qui suit rend
  // le reste du code robuste à leur absence — pas besoin de garder ce
  // fichier en synchronisation manuelle avec l'HTML pour ces deux champs.
  // "Service émetteur" est retiré lui aussi (temporaire cette fois, voir
  // CLAUDE.md : la valeur de ce champ en base contient des doublons
  // apostrophe/casse qui le rendent inutilisable tant que les données ne
  // sont pas corrigées).
  const filtreTypeActe = document.getElementById('filtre-type-acte');
  const filtreNumeroJo = document.getElementById('filtre-numero-jo');
  const filtreTypeDocument = document.getElementById('filtre-type-document');
  const champsFiltres = [filtreTypeActe, filtreNumeroJo, filtreTypeDocument].filter(Boolean);
  const erreurNumeroJo = document.getElementById('erreur-numero-jo');

  // Historique de la discussion en cours, envoyé à la gateway avec chaque
  // question pour qu'elle puisse reformuler une question de suivi ("et
  // l'article 12 ?") en question autonome (voir ReponseLLM.corriger_question
  // côté Service 6). Réinitialisé par "Nouvelle discussion". Pas de
  // structure de messages réactive ici (contrairement à app.ts côté
  // Angular) : on l'alimente donc directement à chaque réponse reçue,
  // plutôt que de la reconstruire depuis le DOM affiché.
  const NOMBRE_MAX_TOURS_HISTORIQUE = 6;
  let historiqueConversation = [];

  // AbortController de la requête /api/chat en cours, ou null si aucune
  // n'est en vol. Permet au bouton "Envoyer" de se transformer en bouton
  // "Arrêter" pendant l'attente de la réponse (voir basculerBoutonEnvoyer
  // et envoyerQuestion plus bas).
  let requeteEnCours = null;

  // true entre le moment où "Nouvelle discussion" annule une requête en
  // vol et celui où le catch(AbortError) de envoyerQuestion s'exécute :
  // évite d'afficher "Requête annulée." dans la conversation qui vient
  // d'être vidée (voir les deux usages plus bas).
  let annulationPourNouvelleDiscussion = false;

  // Même principe que ci-dessus, pour distinguer une annulation par
  // dépassement du délai maximal (voir envoyerQuestion) d'une annulation
  // manuelle par le bouton "Arrêter" : sans timeout, une gateway qui ne
  // répond jamais laissait la page bloquée indéfiniment en mode "Arrêter"
  // sans aucun message expliquant pourquoi.
  let delaiRequeteDepasse = false;

  // Valeurs de numero_jo réellement présentes dans Qdrant (remplies par
  // chargerFiltresDisponibles ci-dessous). Ce champ reste en texte libre
  // avec suggestions (<datalist>, voir MARKUP_WIDGET) plutôt qu'en <select>
  // à cause du grand nombre de valeurs possibles (~1500 numéros de JO) —
  // mais contrairement à un <select>, une <datalist> n'empêche pas de
  // taper une valeur qui ne correspond à rien : envoyée telle quelle, elle
  // ferait échouer silencieusement le filtre côté Service 5 (correspondance
  // exacte, voir recherche_document.py:construire_filtre). On vérifie donc
  // dans envoyerQuestion() que la valeur tapée fait bien partie de cette
  // liste avant de l'envoyer.
  let valeursNumeroJoConnues = [];

  function basculerPanneau() {
    panneau.classList.toggle('ouvert');
    if (panneau.classList.contains('ouvert')) {
      champSaisie.focus();
    }
  }

  bulle.addEventListener('click', basculerPanneau);
  boutonFermer.addEventListener('click', basculerPanneau);

  boutonFiltresBascule.addEventListener('click', function () {
    panneauFiltres.classList.toggle('ouvert');
    texteFiltresBascule.textContent =
      (panneauFiltres.classList.contains('ouvert') ? '▴' : '▾') + ' Filtres';
  });

  // Badge visible même quand le panneau est replié : sans ça, un filtre
  // laissé actif après avoir fermé le panneau passe complètement inaperçu.
  function mettreAJourBadgeFiltres() {
    const nombreActifs = champsFiltres.filter(function (champ) {
      return champ.value.trim() !== '';
    }).length;

    if (nombreActifs > 0) {
      badgeFiltres.textContent = String(nombreActifs);
      badgeFiltres.hidden = false;
    } else {
      badgeFiltres.hidden = true;
    }
  }

  // Boutons "✕" : un par filtre (voir index.html, data-cible pointe vers
  // l'id du champ). Affichés seulement quand le champ correspondant n'est
  // pas vide — plus intuitif que de devoir re-sélectionner l'option vide
  // d'un menu déroulant pour retirer un filtre.
  const boutonsEffacerFiltre = Array.prototype.slice.call(
    document.querySelectorAll('.effacer-filtre')
  );

  function mettreAJourBoutonsEffacer() {
    boutonsEffacerFiltre.forEach(function (bouton) {
      const champ = document.getElementById(bouton.dataset.cible);
      bouton.hidden = !champ || champ.value.trim() === '';
    });
  }

  boutonsEffacerFiltre.forEach(function (bouton) {
    bouton.addEventListener('click', function () {
      const champ = document.getElementById(bouton.dataset.cible);
      if (!champ) return;
      champ.value = '';
      mettreAJourBadgeFiltres();
      mettreAJourBoutonsEffacer();
      champ.focus();
    });
  });

  function surChangementFiltre() {
    mettreAJourBadgeFiltres();
    mettreAJourBoutonsEffacer();
  }

  champsFiltres.forEach(function (champ) {
    champ.addEventListener('input', surChangementFiltre);
    champ.addEventListener('change', surChangementFiltre);
  });

  // Numéro de JO : champ texte libre avec suggestions (<datalist>), donc
  // rien n'empêche de taper une valeur qui ne correspond à aucun document
  // réel — un tel filtre, envoyé tel quel, ferait échouer silencieusement
  // la recherche côté Service 5 (correspondance exacte, voir
  // recherche_document.py:construire_filtre). On valide donc la valeur
  // tapée contre valeursNumeroJoConnues (remplies par
  // chargerFiltresDisponibles ci-dessous) à chaque frappe, et on marque le
  // champ en rouge tant que la valeur n'est ni vide ni exactement une
  // valeur connue — pas de trim() : "7612 " ne doit pas être considéré
  // valide juste parce qu'il correspond à "7612" une fois nettoyé.
  function validerChampFiltre(champ, elementErreur, valeursConnues) {
    const valeur = champ.value;
    const estValide = valeur === '' || valeursConnues.indexOf(valeur) !== -1;
    champ.classList.toggle('champ-invalide', !estValide);
    if (elementErreur) {
      elementErreur.hidden = estValide;
    }
    return estValide;
  }

  filtreNumeroJo.addEventListener('input', function () {
    validerChampFiltre(filtreNumeroJo, erreurNumeroJo, valeursNumeroJoConnues);
  });

  // Peuple les menus déroulants ("Type d'acte", "Type de document") et les
  // listes d'autocomplétion ("Numéro de JO", "Service émetteur") avec les
  // valeurs réellement présentes dans Qdrant (voir /api/filtres côté
  // gateway), plutôt que de laisser taper des valeurs qui ne correspondent
  // à rien.
  async function chargerFiltresDisponibles() {
    try {
      // timeout : sans lui, une gateway qui ne répond jamais laisse cet
      // appel de démarrage bloqué indéfiniment (pas grave en soi, les
      // filtres restent utilisables en texte libre, mais autant échouer
      // proprement que de rester en attente pour rien).
      const reponse = await fetch(URL_FILTRES, { signal: AbortSignal.timeout(10000) });
      if (!reponse.ok) throw new Error('HTTP ' + reponse.status);
      const donnees = await reponse.json();

      function remplirSelect(select, valeurs) {
        if (!select) return; // champ retiré pour l'instant (voir index.html)
        (valeurs || []).forEach(function (valeur) {
          const option = document.createElement('option');
          option.value = valeur;
          option.textContent = valeur;
          select.appendChild(option);
        });
      }

      function remplirDatalist(id, valeurs) {
        const liste = document.getElementById(id);
        (valeurs || []).forEach(function (valeur) {
          const option = document.createElement('option');
          option.value = valeur;
          liste.appendChild(option);
        });
      }

      remplirSelect(filtreTypeActe, donnees.types_acte);
      remplirSelect(filtreTypeDocument, donnees.types_document);
      remplirDatalist('liste-numeros-jo', donnees.numeros_jo);

      valeursNumeroJoConnues = donnees.numeros_jo || [];
    } catch (erreur) {
      // Pas bloquant : les champs restent utilisables (texte libre) si la
      // gateway est momentanément injoignable.
      console.warn('Impossible de charger les filtres disponibles :', erreur);
    }
  }

  chargerFiltresDisponibles();

  // "Nouvelle discussion" : efface l'historique affiché et repart du
  // message d'accueil, sans fermer le widget ni toucher aux filtres.
  boutonNouvelleDiscussion.addEventListener('click', function () {
    // Sans ça, une requête encore en vol au moment du clic finissait par
    // ajouter sa réponse (et pousser son tour dans historiqueConversation)
    // dans la conversation qui vient d'être vidée — réponse fantôme et
    // historique corrompu envoyé au backend pour la question suivante.
    if (requeteEnCours) {
      annulationPourNouvelleDiscussion = true;
      requeteEnCours.abort();
    }
    zoneMessages.innerHTML = '';
    historiqueConversation = [];
    ajouterMessage(MESSAGE_ACCUEIL, 'bot');
  });

  // ===================== Rendu markdown minimal =====================

  // Échappe le HTML AVANT d'appliquer les transformations markdown, pour
  // qu'un texte de réponse ne puisse jamais injecter de balises (la
  // réponse vient du LLM, pas directement de l'utilisateur, mais mieux
  // vaut ne jamais faire confiance à du contenu inséré via innerHTML).
  function echapperHtml(texte) {
    const div = document.createElement('div');
    div.textContent = texte;
    return div.innerHTML;
  }

  function appliquerGras(texte) {
    const avecGras = texte.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
    // Le LLM échappe parfois un astérisque littéral ("a\*T") pour éviter
    // qu'il soit pris pour du gras : une fois le gras traité, on peut
    // déplier ces échappements sans risque de confusion.
    return avecGras.replace(/\\([*_#])/g, '$1');
  }

  // Convertisseur markdown minimal (pas de dépendance externe, pour rester
  // léger dans un widget) : couvre juste ce que le LLM produit en pratique
  // (titres, gras, listes à puces, paragraphes) — pas un parser complet.
  function markdownVersHtml(texte) {
    const lignes = echapperHtml(texte).split('\n');
    let html = '';
    let dansListe = false;

    lignes.forEach(function (ligne) {
      const ligneTitre = ligne.match(/^(#{1,6})\s+(.*)$/);
      const ligneListe = ligne.match(/^[-*]\s+(.*)$/);

      if (ligneTitre) {
        if (dansListe) { html += '</ul>'; dansListe = false; }
        const niveau = Math.min(ligneTitre[1].length, 6);
        html += '<h' + niveau + '>' + appliquerGras(ligneTitre[2]) + '</h' + niveau + '>';
      } else if (ligneListe) {
        if (!dansListe) { html += '<ul>'; dansListe = true; }
        html += '<li>' + appliquerGras(ligneListe[1]) + '</li>';
      } else {
        if (dansListe) { html += '</ul>'; dansListe = false; }
        html += ligne.trim() === '' ? '<br>' : '<p>' + appliquerGras(ligne) + '</p>';
      }
    });

    if (dansListe) html += '</ul>';
    return html;
  }

  // Icônes du bouton "copier" : la coche remplace temporairement le
  // pictogramme de copie pour confirmer l'action (voir copierTexte).
  const ICONE_COPIER =
    '<svg class="icone-copier" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">' +
      '<rect x="8" y="8" width="12" height="12" rx="2" stroke="currentColor" stroke-width="1.6"/>' +
      '<path d="M5 15V6a1 1 0 0 1 1-1h9" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/>' +
    '</svg>';
  const ICONE_COPIE =
    '<svg class="icone-copier" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">' +
      '<polyline points="4 12 9 17 20 6" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>' +
    '</svg>';

  // Repli pour les contextes sans navigator.clipboard (page servie en
  // http:// non localhost, vieux navigateur) : Clipboard API exige un
  // contexte sécurisé, document.execCommand('copy') non.
  function copierTexteRepli(texte) {
    const zoneTexte = document.createElement('textarea');
    zoneTexte.value = texte;
    // Hors écran plutôt que display:none : certains navigateurs refusent
    // de sélectionner/copier un élément non rendu.
    zoneTexte.style.position = 'fixed';
    zoneTexte.style.top = '-1000px';
    zoneTexte.style.opacity = '0';
    document.body.appendChild(zoneTexte);
    zoneTexte.focus();
    zoneTexte.select();
    try {
      document.execCommand('copy');
    } catch (erreur) {
      console.warn('Copie impossible :', erreur);
    }
    document.body.removeChild(zoneTexte);
  }

  // Feedback visuel bref (coche) sur le bouton cliqué, qu'importe la
  // méthode de copie utilisée.
  function confirmerCopie(bouton) {
    bouton.innerHTML = ICONE_COPIE;
    bouton.classList.add('copie');
    setTimeout(function () {
      bouton.innerHTML = ICONE_COPIER;
      bouton.classList.remove('copie');
    }, 1200);
  }

  function copierTexte(texte, bouton) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(texte)
        .then(function () { confirmerCopie(bouton); })
        .catch(function () {
          copierTexteRepli(texte);
          confirmerCopie(bouton);
        });
    } else {
      copierTexteRepli(texte);
      confirmerCopie(bouton);
    }
  }

  function ajouterMessage(texte, type) {
    const bulleMsg = document.createElement('div');
    bulleMsg.className = 'chatbot-message ' + type;

    const contenu = document.createElement('div');
    contenu.className = 'chatbot-message-contenu';
    if (type === 'bot') {
      contenu.innerHTML = markdownVersHtml(texte);
    } else {
      contenu.textContent = texte;
    }
    bulleMsg.appendChild(contenu);

    // Pas de bouton "copier" sur le message "..." affiché pendant le
    // chargement (type 'chargement') : il n'y a rien d'utile à copier.
    if (type === 'bot' || type === 'utilisateur') {
      const barre = document.createElement('div');
      barre.className = 'chatbot-message-barre';

      const boutonCopier = document.createElement('button');
      boutonCopier.type = 'button';
      boutonCopier.className = 'chatbot-copier';
      boutonCopier.title = 'Copier';
      boutonCopier.setAttribute('aria-label', 'Copier le message');
      boutonCopier.innerHTML = ICONE_COPIER;
      boutonCopier.addEventListener('click', function () {
        copierTexte(texte, boutonCopier);
      });

      barre.appendChild(boutonCopier);
      bulleMsg.appendChild(barre);
    }

    zoneMessages.appendChild(bulleMsg);
    zoneMessages.scrollTop = zoneMessages.scrollHeight;
    return bulleMsg;
  }

  // ===================== Sources =====================

  // Même encodage que côté Angular (voir ouvrirDocument() dans app.ts) :
  // chaque segment du chemin MinIO doit être encodé séparément, sinon les
  // "/" du chemin lui-même se retrouveraient encodés en %2F.
  function construireUrlPdf(idDocument) {
    const cheminEncode = idDocument.split('/').map(encodeURIComponent).join('/');
    return URL_GATEWAY_BASE + '/api/documents/' + cheminEncode;
  }

  function tronquer(texte, max) {
    if (!texte) return '';
    return texte.length > max ? texte.slice(0, max) + '…' : texte;
  }

  // Attend que la fenêtre PDF.js ait fini de charger le document (pas
  // seulement son interface) avant de lancer la recherche — équivalent de
  // l'événement (pdfLoaded) déclenchant surPdfCharge() côté Angular.
  // PDF.js n'expose pas un simple événement "prêt" facile à écouter depuis
  // l'extérieur de la fenêtre, donc on sonde périodiquement pdfDocument.
  function attendrePdfPret(fenetre, callback, tentatives) {
    tentatives = tentatives || 0;

    if (fenetre.closed || tentatives > 150) {
      return; // fenêtre fermée, ou ~15s écoulées sans que le PDF soit prêt
    }

    let pret = false;
    try {
      pret = !!(
        fenetre.PDFViewerApplication &&
        fenetre.PDFViewerApplication.initialized &&
        fenetre.PDFViewerApplication.pdfDocument
      );
    } catch (erreur) {
      // Rien à faire : la fenêtre est encore en train de se charger.
    }

    if (pret) {
      callback(fenetre);
      return;
    }

    setTimeout(function () {
      attendrePdfPret(fenetre, callback, tentatives + 1);
    }, 100);
  }

  // Ouvre le PDF dans une nouvelle fenêtre PDF.js, puis lance
  // automatiquement une recherche sur l'extrait trouvé — exactement la
  // même logique que surPdfCharge()/pdfViewerService.find() côté Angular
  // (voir frontend/src/app/app.ts), juste dans une fenêtre séparée plutôt
  // que dans un panneau intégré à l'app.
  //
  // Piège : PDF.js refuse par sécurité de charger un fichier dont
  // l'origine diffère de celle du visualiseur (voir validateFileURL dans
  // pdfjs/web/viewer.mjs — il compare l'origine de "file" à
  // window.location.href et bloque silencieusement si elles diffèrent,
  // SANS faire de requête réseau). Ici le visualiseur est sur
  // localhost:5500 et le PDF sur la gateway (localhost:8000) : deux
  // origines différentes. On contourne ça en récupérant le PDF nous-mêmes
  // (le CORS de la gateway l'autorise) et en le passant en "blob:", dont
  // l'origine est celle de la page qui l'a créé — donc la nôtre.
  function ouvrirPdfEtChercher(idDocument, extrait) {
    // On ouvre la fenêtre TOUT DE SUITE, de façon synchrone : un
    // window.open() lancé après un fetch (donc après un await) perd le
    // lien avec le clic de l'utilisateur et se fait bloquer comme popup
    // par la plupart des navigateurs. On la redirigera une fois le PDF
    // récupéré.
    const nouvelleFenetre = window.open('', '_blank');

    if (!nouvelleFenetre) {
      console.warn('Fenêtre PDF bloquée par le navigateur (popup).');
      return;
    }

    // Sans timeout, un serveur qui ne répond jamais (au lieu de renvoyer
    // une erreur) laisse la fenêtre PDF bloquée indéfiniment sur un onglet
    // vide, sans aucun moyen simple de s'en rendre compte.
    fetch(construireUrlPdf(idDocument), { signal: AbortSignal.timeout(30000) })
      .then(function (reponse) {
        if (!reponse.ok) throw new Error('HTTP ' + reponse.status);
        return reponse.blob();
      })
      .then(function (blob) {
        const urlBlob = URL.createObjectURL(blob);
        nouvelleFenetre.location.href =
          new URL('pdfjs/web/viewer.html', URL_SCRIPT_WIDGET).href +
          '?file=' + encodeURIComponent(urlBlob);

        // Le blob PDF reste en mémoire tant que urlBlob n'est pas révoquée
        // explicitement — sans ça, chaque source ouverte au fil d'une
        // session longue s'accumule sans jamais être libérée. On la
        // révoque dès que la fenêtre du visualiseur est fermée (sondage
        // simple : pas d'évènement fiable pour "fenêtre externe fermée").
        const idSondageFermeture = setInterval(function () {
          if (nouvelleFenetre.closed) {
            clearInterval(idSondageFermeture);
            URL.revokeObjectURL(urlBlob);
          }
        }, 2000);

        if (extrait) {
          attendrePdfPret(nouvelleFenetre, function (fenetre) {
            lancerRecherche(fenetre, extrait);
          });
        }
      })
      .catch(function (erreur) {
        console.error('Impossible de récupérer le PDF :', erreur);
        if (!nouvelleFenetre.closed) {
          nouvelleFenetre.close();
        }
      });
  }

  function lancerRecherche(fenetre, extrait) {
    fenetre.PDFViewerApplication.eventBus.dispatch('find', {
      source: fenetre,
      type: '',
      query: extrait,
      phraseSearch: true,
      caseSensitive: false,
      entireWord: false,
      highlightAll: true,
      findPrevious: false,
    });
  }

  // Affiche les sources sous forme de petites cartes cliquables : ouvre le
  // PDF dans une nouvelle fenêtre PDF.js et saute directement au passage
  // trouvé (voir ouvrirPdfEtChercher ci-dessus).
  function ajouterSources(sources) {
    if (!sources || sources.length === 0) return;

    const conteneur = document.createElement('div');
    conteneur.className = 'chatbot-sources';

    sources.forEach(function (source) {
      const carte = document.createElement('button');
      carte.type = 'button';
      carte.className = 'chatbot-source-carte';
      // Construction DOM (textContent) plutôt que innerHTML : titre_document
      // et numero_jo viennent des métadonnées du document et ne doivent
      // jamais être insérés comme HTML brut, même mécanisme de précaution
      // que echapperHtml() utilisé pour la réponse du LLM plus haut. Produit
      // exactement la même structure DOM (texte + <br> + <span class="page">)
      // qu'avant, donc aucun changement sur le clic/l'ouverture du document
      // (le gestionnaire de clic est posé sur le bouton carte lui-même, pas
      // sur son contenu).
      carte.appendChild(document.createTextNode(tronquer(source.titre_document || 'Document', 70)));
      if (source.numero_jo) {
        carte.appendChild(document.createElement('br'));
        const page = document.createElement('span');
        page.className = 'page';
        page.textContent = 'JO n° ' + source.numero_jo;
        carte.appendChild(page);
      }
      carte.addEventListener('click', function () {
        ouvrirPdfEtChercher(source.id_document, source.extrait);
      });
      conteneur.appendChild(carte);
    });

    zoneMessages.appendChild(conteneur);
    zoneMessages.scrollTop = zoneMessages.scrollHeight;
  }

  // ===================== Envoi des questions =====================

  // Fait basculer le bouton "Envoyer" entre son état normal et un état
  // "Arrêter" pendant qu'une requête est en cours — cliquer dessus dans cet
  // état annule la requête via requeteEnCours.abort() (voir plus bas)
  // plutôt que d'en envoyer une nouvelle.
  function basculerBoutonEnvoyer(enCours) {
    boutonEnvoyer.textContent = enCours ? 'Arrêter' : 'Envoyer';
    boutonEnvoyer.classList.toggle('arret', enCours);
  }

  async function envoyerQuestion() {
    // Une requête est déjà en vol : le bouton est alors en mode "Arrêter"
    // (voir l'écouteur de clic plus bas, qui appelle requeteEnCours.abort()
    // plutôt que cette fonction) — Entrée ne doit pas en déclencher une
    // deuxième par-dessus.
    if (requeteEnCours) return;

    const question = champSaisie.value.trim();
    if (!question) return;

    ajouterMessage(question, 'utilisateur');
    champSaisie.value = '';

    const controleur = new AbortController();
    requeteEnCours = controleur;
    basculerBoutonEnvoyer(true);

    // 90s : généreux au-delà du timeout Groq côté service-6 (60s) pour
    // laisser le temps à la chaîne complète gateway -> service-5 ->
    // service-6 de répondre normalement, tout en bornant l'attente plutôt
    // que de rester bloqué indéfiniment si la gateway ne répond jamais.
    const idDelaiMax = setTimeout(function () {
      delaiRequeteDepasse = true;
      controleur.abort();
    }, 90000);

    // numero_jo : mêmes règles qu'en saisie (voir validerChampFiltre plus
    // haut) — une valeur qui ne correspond à rien dans Qdrant n'est jamais
    // envoyée. Le champ est déjà marqué en rouge à ce stade (validation en
    // temps réel), mais ça ne suffit pas : ce repère peut être hors de vue
    // (panneau de filtres refermé, scroll) au moment où la réponse arrive,
    // laissant croire que le filtre tapé a bien été appliqué. On répète
    // donc l'avertissement dans le fil de discussion, juste avant la
    // réponse concernée.
    const numeroJoTape = filtreNumeroJo.value;
    const numeroJoValide = validerChampFiltre(filtreNumeroJo, erreurNumeroJo, valeursNumeroJoConnues);
    const numeroJo = numeroJoValide ? numeroJoTape : '';
    if (!numeroJoValide) {
      ajouterMessage(
        'Numéro de JO "' + numeroJoTape + '" inconnu : recherche effectuée sans ce filtre.',
        'bot'
      );
    }

    const messageChargement = ajouterMessage('...', 'chargement');

    // La gateway ignore déjà les filtres vides, pas besoin de les retirer
    // ici avant l'envoi (voir gateway/main.py). service_emetteur n'est plus
    // proposé côté widget (voir CLAUDE.md : doublons apostrophe/casse en
    // base qui le rendent inutilisable), mais la gateway l'accepte toujours
    // en optionnel — on envoie donc simplement une chaîne vide.
    const corpsRequete = {
      question: question,
      type_acte: filtreTypeActe ? filtreTypeActe.value : '',
      numero_jo: numeroJo,
      service_emetteur: '',
      type_document: filtreTypeDocument ? filtreTypeDocument.value : '',
      historique: historiqueConversation,
    };

    try {
      const reponse = await fetch(URL_CHAT, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(corpsRequete),
        signal: controleur.signal,
      });

      if (!reponse.ok) {
        throw new Error('HTTP ' + reponse.status);
      }

      const donnees = await reponse.json();
      const texteReponse = donnees.texte || 'Réponse vide.';
      messageChargement.remove();
      ajouterMessage(texteReponse, 'bot');
      ajouterSources(donnees.sources);

      historiqueConversation.push({ question: question, reponse: texteReponse });
      if (historiqueConversation.length > NOMBRE_MAX_TOURS_HISTORIQUE) {
        historiqueConversation = historiqueConversation.slice(-NOMBRE_MAX_TOURS_HISTORIQUE);
      }
    } catch (erreur) {
      messageChargement.remove();
      if (erreur.name === 'AbortError') {
        if (delaiRequeteDepasse) {
          delaiRequeteDepasse = false;
          ajouterMessage(
            "Le serveur met trop de temps à répondre. Réessaie dans un instant.",
            'bot'
          );
        } else if (annulationPourNouvelleDiscussion) {
          // Annulée par "Nouvelle discussion", pas par le bouton "Arrêter" :
          // la conversation a déjà été vidée et affiche le message
          // d'accueil, pas la peine d'y ajouter "Requête annulée." après coup.
          annulationPourNouvelleDiscussion = false;
        } else {
          // Requête annulée volontairement via le bouton "Arrêter" : pas une
          // vraie erreur, pas besoin d'inquiéter l'utilisateur avec le
          // message réseau ci-dessous.
          ajouterMessage('Requête annulée.', 'bot');
        }
      } else {
        ajouterMessage(
          "Impossible de joindre le chatbot (" + erreur.message + "). " +
          "Vérifie que la gateway tourne sur " + URL_CHAT + " et que " +
          "cette page est autorisée côté CORS.",
          'bot'
        );
        console.error('Erreur widget chatbot :', erreur);
      }
    } finally {
      clearTimeout(idDelaiMax);
      requeteEnCours = null;
      basculerBoutonEnvoyer(false);
    }
  }

  boutonEnvoyer.addEventListener('click', function () {
    if (requeteEnCours) {
      requeteEnCours.abort();
      return;
    }
    envoyerQuestion();
  });
  champSaisie.addEventListener('keydown', function (e) {
    if (e.key === 'Enter') {
      e.preventDefault();
      envoyerQuestion();
    }
  });

  ajouterMessage(MESSAGE_ACCUEIL, 'bot');
})();
