/*
 * Composant principal du chatbot du Journal Officiel.
 *
 * Gère l'interface utilisateur complète :
 * - Envoi de questions au RAG (POST /api/chat) et gere aussi l'affichage au fur et à mesure de la réponse 
 * - Affichage des sources PDF pour chaque réponse avec ouverture directe à la bonne page
 */
import { Component, ElementRef, HostBinding, ViewChild, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { HttpClient } from '@angular/common/http';
import { Subscription } from 'rxjs';
import { MarkdownModule } from 'ngx-markdown';
import { NgxExtendedPdfViewerModule, NgxExtendedPdfViewerService } from 'ngx-extended-pdf-viewer';

interface Source {
  id_document: string;
  titre_document: string;
  page: number;
  url_document?: string;
  // Court extrait du texte réellement trouvé (voir extraire_ancre_recherche
  // côté gateway) : utilisé pour recherche automatique à
  // l'ouverture du PDF, pour arriver pile a la bbonne page
  
  extrait?: string;
}

interface Message {
  expediteur: 'user' | 'bot' | 'bienvenue';
  texte: string;
  sources?: Source[];
  copie?: boolean;
}

@Component({
  selector: 'app-root',
  standalone: true,
  imports: [CommonModule, FormsModule, MarkdownModule, NgxExtendedPdfViewerModule],
  templateUrl: './app.html',
  styleUrls: ['./app.scss']
})
export class AppComponent {

  @ViewChild('conteneurMessages') conteneurMessages!: ElementRef;
  @ViewChild('zoneTexte') zoneTexte!: ElementRef;

  barreLateraleOuverte = false;
  pdfEstVisible = false;
  documentActif = '';
  titreDocumentActif = '';
  pageActive = 1;
  enChargement = false;
  // Chaîne simple (pas besoin de DomSanitizer.bypassSecurityTrustResourceUrl
  // ici) : ngx-extended-pdf-viewer charge lui-même le PDF, il ne s'agit pas
  // d'une iframe affichée directement par le navigateur.
  urlDocumentActif: string | null = null;
  // Terme de recherche à lancer automatiquement une fois le PDF chargé
  // (voir surPdfCharge()).
  extraitRecherche: string | null = null;
  messageSaisi: string = '';

  // Filtres optionnels envoyés avec la question (voir RequeteChat côté
  // gateway) : vides par défaut, la gateway les ignore tant qu'ils sont vides.
  filtresOuverts = false;
  filtreTypeActe = '';
  filtreNumeroJo = '';
  filtreServiceEmetteur = '';
  filtreTypeDocument = '';

  // Nombre de filtres réellement renseignés : sert à afficher un badge sur
  // le bouton "Filtres" quand le panneau est replié, pour ne pas oublier
  // qu'un filtre reste actif en arrière-plan.
  get nombreFiltresActifs(): number {
    return [
      this.filtreTypeActe,
      this.filtreNumeroJo,
      this.filtreServiceEmetteur,
      this.filtreTypeDocument,
    ].filter(valeur => valeur.trim() !== '').length;
  }


  // Tant que l'utilisateur reste en bas de la conversation, on continue à
  // faire défiler automatiquement. S'il remonte pendant que le bot répond,
  // on arrête de le ramener de force en bas.
  defilementAutoActif = true;


  // Abonnement HTTP en cours (question envoyée, réponse pas encore reçue) —
  // permet d'annuler l'appel si l'utilisateur clique sur "Arrêter".
  private abonnementReponse?: Subscription;


  // Id du setInterval de l'effet machine à écrire, pour pouvoir le stopper.
  private intervalleEcriture?: ReturnType<typeof setInterval>;

  // Mode sombre : la classe est posée sur l'hôte (<app-root>), donc visible
  // par les sélecteurs :host(.mode-sombre) dans app.scss.
  @HostBinding('class.mode-sombre') modeSombre = false;

  messages = signal<Message[]>([
    {
      expediteur: 'bienvenue',
      texte: 'Posez vos questions sur les textes publiés au Journal Officiel du Sénégal.'
    }
  ]);

  constructor(
    private http: HttpClient,
    private pdfViewerService: NgxExtendedPdfViewerService
  ) {
    // Au chargement de la page, on relit le choix de thème sauvegardé la
    // dernière fois (localStorage survit à la fermeture du navigateur,
    // contrairement aux propriétés du composant qui repartent à zéro).
    this.modeSombre = localStorage.getItem('mode-sombre') === 'true';
  }

  basculerMenu() {
    this.barreLateraleOuverte = !this.barreLateraleOuverte;
  }

  // Affiche/cache le petit panneau de filtres au-dessus de la zone de saisie.
  basculerFiltres() {
    this.filtresOuverts = !this.filtresOuverts;
  }

  // Appelé par le bouton "Mode sombre / Mode clair" du menu.
  // On inverse juste le booléen : @HostBinding (voir plus haut) se charge
  // tout seul d'ajouter/enlever la classe .mode-sombre sur <app-root>.
  // On sauvegarde aussi le choix pour qu'il soit conservé au prochain
  // chargement de la page.
  basculerModeSombre() {
    this.modeSombre = !this.modeSombre;
    localStorage.setItem('mode-sombre', String(this.modeSombre));
  }

  nouvelleDiscussion() {
    this.arreterReponse();
    this.messages.set([
      {
        expediteur: 'bienvenue',
        texte: 'Posez vos questions sur les textes publiés au Journal Officiel du Sénégal.'
      }
    ]);
    this.messageSaisi = '';
    // On repart sur une base propre, filtres compris.
    this.filtreTypeActe = '';
    this.filtreNumeroJo = '';
    this.filtreServiceEmetteur = '';
    this.filtreTypeDocument = '';
    this.defilementAutoActif = true;
    this.fermerDocument();

    if (this.zoneTexte) {
      this.zoneTexte.nativeElement.style.height = '20px';
    }
  }

  tronquerTitre(titre: string, max = 72): string {
    if (!titre) return '';
    return titre.length > max ? titre.slice(0, max) + '…' : titre;
  }

 ouvrirDocument(idDoc: string, page: number, titreDoc: string = '', extrait: string = '') {
  this.documentActif = idDoc;
  this.titreDocumentActif = titreDoc || idDoc;
  this.pageActive = page;
  this.pdfEstVisible = true;
  // On garde l'extrait de côté : on ne peut lancer la recherche que
  // lorsque ngx-extended-pdf-viewer aura fini de charger le document,
  // voir surPdfCharge() ci-dessous (déclenché par (pdfLoaded) dans app.html).
  this.extraitRecherche = extrait || null;

  if (!idDoc) {
    this.urlDocumentActif = null;
    return;
  }

  const cheminEncode = idDoc.split('/').map(encodeURIComponent).join('/');
  // Chemin relatif (même origine que le front) : nginx relaie /api/documents/
  // vers la gateway (voir nginx.conf). Avant, l'URL pointait directement sur
  // http://127.0.0.1:8000, ce qui rendait l'iframe cross-origin et bridait
  // le lecteur PDF du navigateur (recherche/Ctrl+F désactivés).
  const nouvelleUrl = `/api/documents/${cheminEncode}`;

  // Même document déjà ouvert (une autre question a renvoyé une source
  // dans le même PDF, juste à une autre page/extrait) : [src] ne change
  // pas de valeur, donc Angular ne réinstancie pas le lecteur et
  // (pdfLoaded) ne se redéclenche jamais — surPdfCharge() ne serait donc
  // jamais appelé pour ce nouvel extrait. On relance nous-mêmes la
  // recherche immédiatement, puisque le PDF est déjà chargé et prêt.
  if (this.urlDocumentActif === nouvelleUrl) {
    if (this.extraitRecherche) {
      this.pdfViewerService.find(this.extraitRecherche, { highlightAll: true });
    }
    return;
  }

  this.urlDocumentActif = nouvelleUrl;
}

  // Appelé quand ngx-extended-pdf-viewer a fini de charger le PDF.
  // On lance alors la recherche automatique sur l'extrait du texte trouvé
  // (voir extraire_ancre_recherche côté gateway) : à défaut de connaître la
  // vraie page, on saute directement au passage surligné.
  surPdfCharge(): void {
    if (this.extraitRecherche) {
      this.pdfViewerService.find(this.extraitRecherche, { highlightAll: true });
    }
  }

  surEchecChargementPdf(erreur: unknown): void {
    console.error('Échec du chargement du PDF :', erreur);
  }

  fermerDocument() {
    this.pdfEstVisible = false;
    this.documentActif = '';
    this.titreDocumentActif = '';
    setTimeout(() => {
      if (!this.pdfEstVisible) {
        this.urlDocumentActif = null;
        this.extraitRecherche = null;
      }
    }, 400);
  }

  ajusterHauteur(evenement: Event) {
    const element = evenement.target as HTMLTextAreaElement;
    element.style.height = '20px';
    element.style.height = element.scrollHeight + 'px';
  }

  // Empêche le saut de ligne sur Entrée et envoie le message
  gererEntree(evenement: Event) {
    const e = evenement as KeyboardEvent;
    if (!e.shiftKey) {
      e.preventDefault();
      this.envoyerMessage();
    }
  }

  copierReponse(msg: Message) {
    navigator.clipboard.writeText(msg.texte).then(() => {
      msg.copie = true;
      setTimeout(() => { msg.copie = false; }, 2000);
    });
  }

  // Nombre de tours (question + réponse) gardés dans l'historique envoyé à
  // la gateway pour la reformulation des questions de suivi (voir
  // ReponseLLM.corriger_question côté Service 6) : au-delà, le gain de
  // contexte ne justifie plus la taille du payload envoyé à chaque question.
  private static readonly NOMBRE_MAX_TOURS_HISTORIQUE = 6;

  // Reconstruit l'historique de la discussion en cours à partir des
  // messages déjà affichés, sous la forme attendue par la gateway
  // ([{question, reponse}, ...]). Appelée AVANT d'ajouter le nouveau message
  // utilisateur : à ce moment, chaque question déjà envoyée est forcément
  // suivie de sa réponse (le bouton d'envoi est désactivé pendant qu'une
  // réponse est en cours), donc un simple appariement question/bot suffit.
  private construireHistorique(): { question: string; reponse: string }[] {
    const tours: { question: string; reponse: string }[] = [];
    const msgs = this.messages();

    for (let i = 0; i < msgs.length - 1; i++) {
      if (msgs[i].expediteur === 'user' && msgs[i + 1].expediteur === 'bot') {
        tours.push({ question: msgs[i].texte, reponse: msgs[i + 1].texte });
      }
    }

    return tours.slice(-AppComponent.NOMBRE_MAX_TOURS_HISTORIQUE);
  }

  envoyerMessage() {
    // Empêche l'envoi si vide ou si une réponse est déjà en cours
    if (this.messageSaisi.trim() === '' || this.enChargement) {
      return;
    }

    const question = this.messageSaisi;
    const historique = this.construireHistorique();
    this.messages.update(msgs => [...msgs, {
      texte: question,
      expediteur: 'user',
      sources: []
    }]);
    // Index du message utilisateur qu'on vient d'ajouter : si la gateway
    // renvoie une question corrigée (orthographe/accents, voir
    // ReponseLLM.corriger_question côté Service 6), c'est ce message-là
    // qu'on remplacera par la version corrigée une fois la réponse arrivée.
    const indexMessageUtilisateur = this.messages().length - 1;

    this.messageSaisi = '';
    if (this.zoneTexte) {
      this.zoneTexte.nativeElement.style.height = '20px';
    }

    this.enChargement = true;
    // Envoyer un message ramène toujours en bas, même si l'utilisateur
    // avait remonté dans l'historique.
    setTimeout(() => this.forcerDefilementVersLeBas(), 50);

    // La gateway ignore déjà les filtres vides (voir main.py), pas besoin
    // de les enlever ici avant l'envoi.
    const corpsRequete = {
      question: question,
      type_acte: this.filtreTypeActe,
      numero_jo: this.filtreNumeroJo,
      service_emetteur: this.filtreServiceEmetteur,
      type_document: this.filtreTypeDocument,
      historique: historique,
    };

    // On garde la subscription dans abonnementReponse : c'est ce qui permet
    // à arreterReponse() d'annuler l'appel HTTP en cours si l'utilisateur
    // clique sur "Arrêter" avant que la réponse soit arrivée.
    this.abonnementReponse = this.http.post<any>('http://127.0.0.1:8000/api/chat', corpsRequete).subscribe({
      next: (reponseApi) => {
        this.abonnementReponse = undefined;

        // Si la question a été corrigée (orthographe/accents) avant la
        // recherche, on remplace le message affiché par la version
        // corrigée : la gateway ne renvoie ce champ que si elle diffère
        // réellement de ce qui a été tapé (voir gateway/main.py).
        if (reponseApi.question_corrigee) {
          this.messages.update(msgs => {
            const copie = [...msgs];
            if (copie[indexMessageUtilisateur]) {
              copie[indexMessageUtilisateur] = {
                ...copie[indexMessageUtilisateur],
                texte: reponseApi.question_corrigee
              };
            }
            return copie;
          });
        }

        this.afficherReponseProgressive(reponseApi.texte, reponseApi.sources);
      },
      error: (erreur) => {
        this.abonnementReponse = undefined;
        this.enChargement = false;
        console.error("Erreur de communication avec l'API", erreur);
        this.messages.update(msgs => [...msgs, {
          texte: "Désolé, je n'ai pas pu joindre le serveur RAG. Vérifiez que le backend est démarré.",
          expediteur: 'bot'
        }]);
        setTimeout(() => this.faireDefilerVersLeBas(), 50);
      }
    });
  }

  // Bouton "Arrêter" : annule la requête HTTP si la réponse n'est pas encore
  // arrivée, ou coupe l'effet machine à écrire si elle est en train de
  // s'afficher. Dans les deux cas, on libère la saisie pour une autre question.
  arreterReponse(): void {
    // Cas 1 : la question vient d'être envoyée, on attend encore la
    // réponse du backend -> on annule carrément la requête HTTP.
    // (se désabonner d'un HttpClient Angular annule la requête sous-jacente)
    if (this.abonnementReponse) {
      this.abonnementReponse.unsubscribe();
      this.abonnementReponse = undefined;
    }

    // Cas 2 : la réponse est déjà arrivée et s'affiche caractère par
    // caractère -> on coupe juste l'intervalle. Le texte déjà affiché à
    // l'écran reste tel quel, on n'efface rien.
    if (this.intervalleEcriture) {
      clearInterval(this.intervalleEcriture);
      this.intervalleEcriture = undefined;
    }

    // Dans les deux cas, on repasse enChargement à false pour que le
    // bouton redevienne "Envoyer" et que l'utilisateur puisse retaper.
    this.enChargement = false;
  }

  // Effet "machine à écrire" : au lieu d'afficher la réponse d'un coup, on
  // la révèle petit bout par petit bout avec un setInterval, comme si le
  // bot était en train de taper en direct.
  afficherReponseProgressive(texteComplet: string, sources: Source[]) {
    // On ajoute tout de suite un message bot vide : c'est cette entrée-là
    // qu'on va remplir progressivement à chaque tick de l'intervalle.
    const nouveauMessage: Message = { texte: '', expediteur: 'bot', sources: [] };
    this.messages.update(msgs => [...msgs, nouveauMessage]);

    // Index du message qu'on vient de créer, pour savoir lequel mettre à
    // jour à chaque tick (les autres messages ne bougent pas).
    const index = this.messages().length - 1;
    let position = 0; // nombre de caractères déjà révélés
    const vitesse = 12; // ms entre deux "frappes"

    this.intervalleEcriture = setInterval(() => {
      position += 3; // 3 caractères à la fois
      const portion = texteComplet.slice(0, position);

      // On remplace le message à cet index par une copie avec le texte
      // tronqué mis à jour (les signals Angular veulent un nouvel objet,
      // pas une mutation directe, pour détecter le changement).
      this.messages.update(msgs => {
        const copie = [...msgs];
        copie[index] = { ...copie[index], texte: portion };
        return copie;
      });

      this.faireDefilerVersLeBas();

      if (position >= texteComplet.length) {
        // Le texte est entièrement révélé : on arrête l'intervalle...
        clearInterval(this.intervalleEcriture);
        this.intervalleEcriture = undefined;
        // ...on remet le texte complet tel quel (au cas où le découpage
        // par tranches de 3 caractères aurait coupé un caractère spécial),
        // et on ajoute les sources maintenant, pas avant, pour qu'elles
        // n'apparaissent qu'une fois la réponse finie d'afficher.
        this.messages.update(msgs => {
          const copie = [...msgs];
          copie[index] = { ...copie[index], texte: texteComplet, sources: sources };
          return copie;
        });
        this.enChargement = false;
        // La réponse est terminée : on revient en bas, même si l'utilisateur
        // avait remonté pendant l'affichage progressif.
        setTimeout(() => this.forcerDefilementVersLeBas(), 50);
      }
    }, vitesse);
  }

  // Défilement "poli" : ne fait rien si l'utilisateur a désactivé
  // l'auto-scroll en remontant manuellement (voir signalerScrollManuel).
  // Utilisé à chaque tick de l'effet machine à écrire.
  faireDefilerVersLeBas(): void {
    if (!this.defilementAutoActif) return;
    this.defilerVersLeBasMaintenant();
  }

  // Ramène en bas sans condition (envoi d'un message, fin de réponse du bot).
  forcerDefilementVersLeBas(): void {
    this.defilementAutoActif = true;
    this.defilerVersLeBasMaintenant();
  }

  // Fait le défilement pour de vrai : on met scrollTop au maximum
  // (scrollHeight), ce qui revient à dire "va tout en bas". Le try/catch
  // couvre le cas où conteneurMessages n'est pas encore disponible (avant
  // que la vue soit initialisée).
  private defilerVersLeBasMaintenant(): void {
    try {
      this.conteneurMessages.nativeElement.scrollTop = this.conteneurMessages.nativeElement.scrollHeight;
    } catch (erreur) {}
  }

  // Vrai geste utilisateur (molette, tactile) sur la zone de messages : on
  // arrête immédiatement de forcer le retour en bas. Contrairement à
  // l'événement "scroll", "wheel"/"touchmove" ne se déclenchent jamais
  // quand c'est NOUS qui faisons scrollTop = ... par code, donc aucune
  // ambiguïté possible avec nos propres défilements automatiques.
  signalerScrollManuel(): void {
    this.defilementAutoActif = false;
  }

  // Appelé sur chaque scroll. Tant que l'auto-scroll est actif, on ne fait
  // rien ici : on est en train de forcer le défilement nous-mêmes et une
  // mesure prise à ce moment-là (DOM pas encore fini de grandir) pourrait
  // désactiver l'auto-scroll par erreur. La désactivation se fait
  // uniquement via signalerScrollManuel(). Ici, on ne fait que réactiver
  // l'auto-scroll quand l'utilisateur revient près du bas de lui-même.
  verifierPositionScroll(): void {
    if (this.defilementAutoActif) return;

    const element = this.conteneurMessages?.nativeElement;
    if (!element) return;

    const distanceDuBas = element.scrollHeight - element.scrollTop - element.clientHeight;
    if (distanceDuBas < 80) {
      this.defilementAutoActif = true;
    }
  }
}
