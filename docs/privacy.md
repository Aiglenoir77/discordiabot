# Politique de confidentialité (modèle)

> Modèle à adapter : **l'administrateur de chaque installation est le responsable de traitement**. DiscordiaBot est un logiciel libre
> (AGPL-3.0) : ses auteurs n'ont accès à aucune donnée de votre serveur. DiscordiaBot n'est affilié ni à Discord ni à Riot Games.

## Données traitées
Tout est stocké dans la base SQLite de votre installation (`data/discordiabot.db`) ; rien n'est envoyé aux auteurs du logiciel.

| Module | Données personnelles | Conservation |
|---|---|---|
| `levels` | id Discord, pseudo, messages, XP, minutes vocales | tant que le module est actif |
| `economy` | id, pseudo, solde, transactions, achats, parties, réponses au quiz | idem |
| `lol` | id Discord, comptes Riot liés (nom, tag, rang, parties suivies, badges, défis, duo, préférences) ; **parties publiques : les 10 joueurs de la partie** (tiers non liés) | idem ; `/lol delier` retire un compte |
| `moderation` | id, pseudo, sanctions, modérateur, motif | **conservées** (intérêt légitime de modération) |
| `automod` | id, pseudo, **extrait du message** | 90 jours |
| `logs` | id, contenu des messages modifiés/supprimés, vocal, rôles | 30 jours par défaut (`retention_days`) |
| `tickets` | id, pseudo, transcription des échanges | **conservés** (dossier de support) |
| `birthdays` | id, pseudo, jour et mois de naissance (année facultative) | jusqu'à `/anniversaire supprimer` |
| `rules`, `polls`, `giveaways`, `sessions`, `stats` | id et participation | tant que le module est actif |
| Tableau de bord | journal des actions (acteur, action), accès par rôle ou membre | illimitée |

## Droits des membres
Chaque membre dispose sur le serveur de deux commandes :

- `/donnees exporter` : fichier JSON de ses données dans tous les modules (les identifiants de compte Riot n'y figurent pas) ;
- `/donnees effacer` : effacement après confirmation. **Restent conservés** : les sanctions de modération, les tickets, les mises de paris
  (sans identité Riot) et les parties des autres joueurs de LoL. L'effacement est tracé dans le journal du tableau de bord (id du membre et
  nombre de lignes, sans contenu).

## Obligations de l'administrateur
- informer les membres (ce modèle peut être publié dans un salon ou sur le site) et indiquer un contact ;
- traiter les demandes que les commandes ne couvrent pas (sanctions, tickets) au cas par cas ;
- ne pas utiliser les données Riot pour autre chose que le suivi de parties et respecter les conditions de Riot Games.

## Modules tiers
Un module tiers déclare ses tables personnelles dans `member_data` (voir `discordiabot.modules.base.Module`) : elles sont alors incluses dans
l'export et l'effacement. Sans déclaration, ses données ne sont pas couvertes.

## Départ d’un membre

Avec `PURGE_ON_LEAVE=1` (désactivé par défaut), les données d’un membre sont effacées automatiquement quand il quitte le
serveur, avec les mêmes exceptions que `/donnees effacer`. Dans tous les cas, `/donnees effacer` supprime aussi les
transcriptions HTML de ses tickets (les tickets eux-mêmes, sans transcription, sont conservés).

## Durées de conservation

| Donnée | Réglage | Défaut |
|---|---|---|
| Journal d'audit du tableau de bord | `AUDIT_RETENTION_DAYS` | 365 jours (0 = illimité) |
| Connexions au tableau de bord, avec l'adresse IP (`web_logins`) | fixe | 30 jours |
| Journaux du serveur (module `logs`) | tableau de bord > Journaux | 30 jours |
| Statistiques (module `stats`) | tableau de bord > Statistiques | 365 jours |
| Historique des transactions (module `economy`) | tableau de bord > Économie | illimité (les soldes ne dépendent pas de l'historique) |

Les purges s'exécutent au démarrage (audit, transactions) ou périodiquement (connexions, journaux, statistiques).
