# Design system du tableau de bord : « Fluid Functionalism » (portage vanilla)

Référence : Fluid Functionalism (micka_design), https://www.ui-skills.com/skills/mickadesign/fluid-functionalism.
Socle : `platform/discordiabot/web/static/style.css` (jetons + composants) et `platform/discordiabot/web/static/fluid.js` (interactions).
Pas de React, pas de CDN : HTML Jinja + CSS + JS vanilla. Police Inter variable hébergée localement.

## Principes (à respecter partout)
1. **Chaque mouvement rend un changement d'état lisible.** Pas d'animation décorative dans les pages de réglages.
2. **Trois vitesses seulement** : `var(--fast)` 80 ms (survol, focus, fondus), `var(--moderate)` 160 ms (petits
   déplacements, onglets, interrupteurs), `var(--slow)` 240 ms (grandes surfaces, bannières). Courbes :
   `var(--ease-fast)`, `var(--ease-moderate)`, `var(--ease-slow)`. Sorties : `--fast-exit`, `--moderate-exit`,
   `--slow-exit`. **Jamais de durée écrite en dur**, jamais d'animation de top/left/width/height (transform/opacity).
3. **Un seul survol par liste**, qui glisse : mettre `data-fluid-hover` sur le conteneur d'une liste d'éléments
   cliquables (liens, boutons). Seuls les éléments cliquables s'allument. Pas de `:hover` de fond par ligne à côté.
   Tableaux : `fluid.js` l'active automatiquement si les lignes contiennent des liens/boutons, ou `<tr data-href>`.
4. **Typographie Inter** : graisses via `font-variation-settings` (`var(--w-normal)`, `var(--w-semibold)`,
   `var(--w-bold)`), jamais `font-weight`. Rôles : display 28/34 (h1), title 16/22 (h2), subtitle 14/20 (h3),
   body 13/20, caption 12/16 (`small`, `.caption`), micro 11/14. **Pas de MAJUSCULES, pas d'interlettrage, pas de
   sur-titres.** Deux couleurs de texte : `var(--foreground)` et `var(--muted-foreground)` (`.muted`). Rouge = erreurs.
5. **Surfaces sobres** : fond `var(--background)`, cartes `.card` (surface 2, ombre fine, rayon 12), cartes
   imbriquées automatiquement surface 3. Survol/sélection = `var(--hover)` / `var(--active)` (superpositions).
   Un seul accent : `var(--fluid-accent)` (#6B97FF) pour les tracés et graphiques ; `--action` (fond des boutons principaux) et
   `--link` (liens) en sont les versions assez contrastées pour du texte. Textes d'état : `--danger-text`, `--warn-text`, `--good-text`. Statuts : `--success`, `--warning`, `--info`, `--destructive`.
6. **Rayons concentriques** : conteneur 12 → intérieur 8 (retrait 4). Contrôles 8, badges 6.
7. **Clair et sombre** : n'utiliser QUE les variables (aucune couleur en dur sauf aperçus Discord `.dc-preview`).
8. **Mouvement réduit** respecté par le socle (fondus conservés).
9. **Accessibilité** : `:focus-visible` = anneau 1 px accent (socle). Boutons-icônes : `aria-label` + `title`.
   Interrupteurs : `role="switch" aria-checked`.

## Règles taste-skill (appliquées par-dessus, prioritaires)
Référence : taste-skill 2.5.1 (Leonxlnx), `references/motion.md` et `copy.md`, adaptées à une application.
- **Jamais de violet ni de lavande** (accent bleu `--fluid-accent`, teintes froides `--accent-cool`, `--accent-teal`).
- **Trois endroits bougent, rien d'autre** : l'entrée du héros (une fois par visite, `.hero[data-enter]`, titre
  dans `<h1><span>…</span></h1>`, éléments suivants `.enter-item` avec `style="--i:n"`), la couche survol/pression,
  et les échanges déclenchés par un clic (onglets, panneaux). Aucun bloc n'apparaît en fondu au chargement ou au
  défilement (`.reveal` supprimé), pas de parallaxe, pas de lueur qui suit le curseur (`.spotlight` sans effet),
  pas de reflet qui balaie (`.btn.shimmer` sans effet), pas de point qui pulse.
- **Survol et pression** (pointeur fin uniquement) : bouton +1 px puis -1 px et 0,985 au clic (150/120/90 ms,
  `--m-in/--m-out/--m-press`, courbe `--ease-ui`) ; carte contenant un lien (`.card.is-link`) +2 px et bordure plus
  foncée ; carte sans lien immobile. Jamais de rebond ni de dépassement.
- **Un seul compteur animé par page**, dans le héros (`data-ticker`) ; ailleurs la valeur s'affiche directement.
- **Focus** : anneau 2 px à 2 px, sans transition. Champ focalisé : bordure accent + halo doux 3 px.
- **Onglets** : pastille d'encre qui glisse (240 ms), libellé actif couleur du fond.
- **Mobile** : cibles de 44 px minimum (géré par le socle pour boutons, onglets, menu, cases, interrupteurs).
- **Textes** : boutons = verbe + objet (« Enregistrer les réglages », « Publier le règlement », « Ouvrir le
  classement ») ; jamais « En savoir plus », « Découvrir », « Explorer », « Configurer → » ; titres = un nom qui
  désigne la chose ; pas de point d'exclamation dans l'interface (le contenu des messages Discord peut en avoir) ;
  pas de formules creuses (puissant, intuitif, sans effort, révolutionnaire…), pas de légende sous une image.

## Composants disponibles (classes)
- Mise en page : `.page-head` (via `ui.module_header`), `.card`, `.row` (grille auto), `.stack`, `.actions`, `.grid`.
- **Onglets** : `<div class="tabs" data-tabs="x"><button type="button" class="tab" data-tab="id"><span class="lbl">Titre</span></button>…</div>`
  + `<div data-tab-panel="id">…</div>`. Onglet mémorisé dans l'URL (#id). Utiliser pour découper les pages longues
  (ex. Vue d'ensemble / Réglages / Classement / Historique).
- **Sections de réglages** : `<div class="section"><div class="section-head"><h3>Titre</h3><p>Aide</p></div><div class="section-body">champs…</div></div>`
  (titre à gauche, champs à droite ; empilé sur mobile). Plusieurs sections dans une `.card`.
- **Page d'un jeu** : `ui.game_tabs(...)` (cinq onglets communs : apercu, membres, suivi, competition, reglages). `#id` d'un bloc
  ouvre l'onglet et les blocs repliés qui le contiennent.
- **Lignes de réglage ou d'état** : `.set-row` (texte `.tx` à gauche, commande à droite) via `ui.toggle_row`, `ui.channel_row`,
  `ui.link_row`, `ui.status_row` ; plusieurs rôles ou salons : `ui.id_chips(nom, ids, éléments, "role"|"channel", …)`, jamais de `<select multiple>` ; bloc replié `details.card.fold` + `ui.fold_title` ; colonnes `.cols-main` (`.side` passe devant sur téléphone).
- **En-têtes** (un seul `h1` par page, toujours une icône au trait) : `ui.module_header(module, enabled)` pour la page d'un module,
  `ui.sub_header(module, titre, aide, enabled)` pour ses formulaires et fiches (lien de retour compris), `ui.page_header(glyphe, titre, aide)`
  pour les pages du socle. Badges et boutons de la page : dans le bloc `{% call %}`, donc à droite du titre.
- Bouton principal toujours à droite : `.actions.end` dans une carte, pied collant pour un formulaire long.
- Pied de formulaire collant : `<div class="form-footer"><button class="btn primary">Enregistrer</button></div>`.
- Boutons : `.btn` (secondaire teinté), `.btn.primary`, `.btn.ghost`, `.btn.danger`, `.btn.small`;
  `.btn.shimmer` uniquement pour UN appel à l'action vitrine.
- Interrupteur : `<button class="switch on" role="switch" aria-checked="true"><span></span></button>`.
- Badges : `.badge`, `.badge.ok`, `.badge.error`, `.badge.info` (avertissement), `.badge.accent`.
- Messages : `.flash.ok|.error|.info` (contenu dans un `<span>`).
- Tableaux : `.table-wrap > table`.
- État vide : `<div class="empty"><div class="empty-icon">{{ icon('gift') }}</div><h3>Rien ici</h3><p>Explication + action.</p></div>`.
- **Texte coloré** : `--good-text`, `--danger-text`, `--warn-text`, `--link`. `--success`, `--destructive`, `--warning` et `--fluid-accent` sont
  réservés aux points, barres et fonds : en thème clair, ils sont trop pâles pour du texte.
- Point d'état : `.dot` (`.ok`, `.warn`, `.error`).
- Puces : `.chips > .chip` (avec `<button aria-label="Retirer">×</button>`).
- Tuiles chiffres : `.tiles > .tile > .k + .v` ; compteur animé : `data-ticker="1234"` sur `.v`.
- **Icônes** : `{{ icon('ticket') }}` et `{{ module_icon(module) }}` (`discordiabot/web/icons.py`, tracés SVG de la couleur du texte). Pas d'emoji
  d'interface dans le tableau de bord (restent : aperçus Discord, médailles, listes déroulantes) ; l'emoji d'un module tiers sans `glyph` sert de repli.
- **Accueil** (`home.html`, données de `discordiabot/home.py`) : à traiter, à venir, cartes de module, derniers changements. Pas de héros, pas de
  compteur décoratif : une ligne n'existe que si elle mène à une action ou à une date. Repère du menu : `.n`.
- **Menu sur téléphone** : replié derrière le bouton `data-menu`, fermé par Échap.
- Vitrines (classement public, stats) seulement : `.hero` (aurora + grille), `.spotlight` (lueur qui suit
  la souris), `.bento`.
- Aperçu Discord : `.dc-preview` (+ `.dc-name`, `.dc-embed` avec `--embed-color`).
- Formulaires : `label` (colonne), `label.check` (case à gauche), inputs/select/textarea stylés par défaut,
  macros `_macros.html` (`ui.channel_select`, `ui.role_select`, `ui.checkbox`, `ui.textarea`, `ui.input`).

## À éviter
- `<style>` qui redéfinit les couleurs/boutons/cartes du socle ; couleurs hexadécimales en dur ; `font-weight` ;
  `text-transform: uppercase` ; ombres lourdes ; animations au chargement de chaque élément ; emoji dans chaque titre
  de section (un emoji = l'icône du module, dans l'en-tête seulement, ou dans les onglets avec parcimonie).
- Styles propres à un module : seulement s'ils manquent au socle, dans un `<style>` court en tête du gabarit, en
  n'utilisant que les variables CSS.
