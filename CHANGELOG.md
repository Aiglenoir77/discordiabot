# Journal des changements

Format inspiré de *Keep a Changelog* ; versionnage sémantique du cœur (`discordiabot.__version__`) et du contrat des modules.

## [Non publié]
### Ajouté
- LoL : replay de partie amélioré (icônes vectorielles d'objectifs et dragons, plaques de tourelle comptées et affichées, raccourcis vers les combats, filtre du journal et liens d'extraits partageables `?t=...#replay`).
- LoL : page Collection du joueur (`/public/lol/joueur/{slug}/collection`) avec les défis Riot (`lol-challenges-v1`), catégories, paliers, filtres et maîtrise des champions, chargés en tâche de fond.
- LoL : « Demandez à vos statistiques » sur la page Analyse (question libre ou suggérée au coach IA sur les faits calculés de la page, avec garde-fous anti-injection et cache partagé).
- Pages publiques League of Legends **Objets** (`/public/lol/objets`, `/public/lol/objet/{id}`) et **Runes** (`/public/lol/runes`, `/public/lol/rune/{id}`) : catalogue filtrable, recettes et améliorations, arbres à 4 paliers et statistiques communautaires.
- Page publique de la communauté (`/public`) et ses réglages dans le tableau de bord (`/community`) : désactivée par défaut, sections choisies (sessions, giveaways, classements XP/économie, activité sur 7 jours, liens publics) sans données privées.
- Mode démo complet (`python -m discordiabot.demo`) : tous les 21 modules activés et peuplés avec un serveur fictif en mémoire (membres, salons, rôles, activité) et une option `--lang fr|en`, partagé avec le script de captures.
- Recherche rapide dans le tableau de bord (`Ctrl+K`, `⌘K`, `/` ou bouton **Rechercher…** du menu) : accès direct aux modules, onglets et réglages accessibles au compte connecté.
- Accueil du tableau de bord refait : points à traiter, agenda des sept prochains jours, activité de la semaine, derniers changements de l'équipe ; repères dans le menu, icônes au trait, menu repliable sur téléphone. Chacun n'y voit que ses modules.
- Contrat des modules 1.1.0 : `glyph`, `home_action`, `home_tasks`, `home_events`, `home_panel`, `home_facts` (tous facultatifs).
- `platform/pyproject.toml` (paquet `discordiabot`, Python ≥ 3.14, point d'entrée `discordiabot`) et `platform/requirements.lock` (versions exactes testées) ; test de cohérence.
- RGPD : `/donnees exporter|effacer`, purge optionnelle au départ (`PURGE_ON_LEAVE=1`), transcriptions de tickets effacées ;
  mini-jeux d'argent virtuel désactivés par défaut ; mention de non-affiliation dans le tableau de bord.
- Durées de conservation : `AUDIT_RETENTION_DAYS` (journal d'audit) et historique des transactions de l'économie (réglable).
- `scripts/restore.py` : restauration vérifiée d'une sauvegarde (l'ancienne base est conservée).
- Docker : image publiée `ghcr.io/aiglenoir77/discordiabot` (amd64, arm64), `compose.yaml` utilisable seul, `compose.build.yaml` pour la construire (voir `docs/docker.md`).
- Documentation du site détaillée en français et en anglais : application Discord, Docker, HTTPS, sauvegardes, dépannage, réglages de chaque module ; noms anglais des commandes corrigés.
- Mode démo hors-ligne : `python -m discordiabot.demo` (données fictives, fausse API Riot, aucun jeton ni clé nécessaire).
- Documentation Zensical bilingue (`docs-site/`, `zensical.toml`, `zensical.en.toml`), contrôle CI informatif, README en anglais et en français.
- Module lol entièrement traduit (français/anglais).
- Internationalisation fr/en : cœur, tableau de bord, commandes slash et modules `alerts`, `automod`, `birthdays`, `customcmds`, `economy`,
  `embeds`, `giveaways`, `levels`, `logs`, `moderation`, `music`, `polls`, `rolemenus`, `rules`, `scheduler`, `sessions`, `stats`, `tempvoice`,
  `tickets`, `welcome` ; sélecteur de langue et liens `hreflang` sur le site public lol.
- Modules externes (dossier ou entry point `discordiabot.modules`), API stable `discordiabot.api`, migrations de schéma versionnées, module d'exemple `hello`.
- Droits des membres : `/donnees exporter` et `/donnees effacer`, `docs/privacy.md`.
- `SECURITY.md`, Dependabot, exemple de service systemd durci, détection de secrets en CI.

### Modifié
- LoL : gestion détaillée d'un membre et de ses comptes Riot déplacée sur sa propre page (`/modules/lol/member/{id}`), allégeant l'onglet Membres ; vouvoiement harmonisé.
- Commandes personnalisées : Dupliquer et Supprimer déplacés dans la fiche de la commande ; styles de tableau inutiles retirés. Giveaways, Statistiques, Sondages, Anniversaires, Alertes, Embeds et Salons temporaires : vouvoiement harmonisé et retour sur l'onglet ouvert après enregistrement.
- Tableau de bord en anglais : confirmations et infobulles qui citent un nom ne sont plus coupées au premier guillemet.
- Journal : événements d'abord, classés par jour, avec recherche, pages et noms lisibles à la place des identifiants. AutoMod : activité en tête, un filtre par ligne, journal allégé. Niveaux : une seule action par membre dans le classement, temps vocal en heures.
- Choix de plusieurs rôles ou salons : une liste et des étiquettes à retirer, identiques sur toutes les pages, à la place des listes à sélection multiple.
- Modération : membres avertis en tête avec la prochaine sanction automatique, historique plus court, dossier d'un membre en un clic. Règlement : aperçu en direct à côté du texte, état publié ou non, lien vers le message sur Discord.
- Menus de rôles : trois onglets (rôles, message, règles) avec l'aperçu à côté, dupliquer et supprimer en haut de page. Bienvenue : un onglet par message, aperçu en direct, enregistrer et tester en un clic.
- League of Legends, économie, anniversaires et statistiques suivent `TZ_NAME` et affichent ce fuseau au lieu de « heure de Paris ».
- Tickets : les demandes à prendre en charge d'abord, la plus ancienne en tête, avec lien vers le salon et fermeture. Sessions : création sur sa propre page, liste avant la semaine, historique à part, jeux modifiables. Messages programmés : dupliquer et supprimer dans la page du message, fuseau de l'instance affiché au lieu de « heure de Paris ».
- Tableau de bord unifié : même en-tête sur toutes les pages (icône, retour, état, actions), icônes au trait à la place des emojis, bouton principal toujours à droite, menu qui défile jusqu'à la page ouverte.
- Statistiques : plus de catégorie réservée par son nom ; une catégorie est protégée si elle contient un salon listé dans `STATS_PROTECTED_CHANNELS`.
- Plus aucun identifiant, URL ou nom propre à une instance dans le code : tout est configurable (`BRAND_NAME`, `GUILD_ID`, `PUBLIC_URL`…).
- Mot de passe du tableau de bord obligatoire, `SECRET_KEY` persistée, écoute locale par défaut.
