# Politique de sécurité

## Signaler une vulnérabilité
Ne publiez **pas** de faille dans une issue publique. Utilisez le signalement privé de GitHub :
*Security* → *Report a vulnerability* sur la page du dépôt. Décrivez l'impact, les étapes de reproduction et la version.
Nous accusons réception sous 7 jours et corrigeons en priorité les failles qui exposent des données de membres ou le tableau de bord.

## Versions prises en charge
Seule la dernière version publiée reçoit des correctifs de sécurité.

## Ce que le projet fait
- tableau de bord protégé par connexion Discord (rôles relus régulièrement) ou mot de passe d'au moins 12 caractères ;
- contrôle d'origine sur tous les formulaires (protection CSRF), cookies de session signés, en-têtes de sécurité et CSP stricte sans ressource externe ;
- limitation de débit sur le site public, sans exposition des identifiants de compte Riot ;
- aucun secret dans le dépôt : `.env` et la base restent sur l'instance (`scripts/check_instance_leaks.py` en CI) ;
- droits des membres : `/donnees exporter` et `/donnees effacer` (voir `docs/privacy.md`).

## Ce qui reste à votre charge
- ne jamais exposer le tableau de bord sans HTTPS (reverse proxy) ;
- les **modules tiers** s'exécutent dans le processus du bot avec tous ses droits : n'installez que du code en qui vous avez confiance ;
- régénérer le token du bot, la clé Riot et le secret OAuth s'ils ont pu fuiter ;
- appliquer les mises à jour (une alerte Dependabot ouvre une PR pour les dépendances Python et les actions CI) ;
- durcir le service systemd : voir `deploy/systemd/discordiabot.service.example`.
