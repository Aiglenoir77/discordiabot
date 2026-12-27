---
title: "Questions fréquentes"
---

## Avant d'installer

### Où trouver le code ?

Sur [GitHub](https://github.com/Aiglenoir77/discordiabot), sous licence AGPL-3.0. Vous pouvez suivre le dépôt pour être prévenu des nouveautés.

### Existe-t-il une version hébergée ?

Non. Chaque communauté installe son propre bot, et ses données restent chez elle.

### Est-ce payant ?

Non. Il n'y a ni abonnement ni fonction réservée. Vous prenez en charge la machine qui fait tourner le bot.

### Un bot peut-il gérer plusieurs serveurs ?

Non, une installation correspond à un serveur Discord.

### Puis-je le garder à côté d'autres bots ?

Oui. Activez seulement les modules dont vous avez besoin, et évitez que deux bots assurent la même fonction, comme les messages de bienvenue.

### Quelle machine faut-il ?

Un petit serveur, un VPS d'entrée de gamme ou un Raspberry Pi 64 bits. La machine doit rester allumée : quand elle s'arrête, le bot aussi.

### Faut-il ouvrir un port sur ma box ?

Non. Le bot se connecte lui-même à Discord. Une ouverture n'est utile que pour publier le site ou le tableau de bord sur Internet : voir [HTTPS et site public](reverse-proxy.md).

### Docker ou Python ?

Docker, sauf si vous voulez modifier le code. L'installation et les mises à jour tiennent en une commande : voir [Installer avec Docker](docker.md).

### Puis-je essayer sans créer de bot ?

Oui, avec la [démo](getting-started.md#essayer-la-demo) : elle utilise des données fictives et n'a pas besoin de Discord.

## Utilisation

### Le bot ne donne pas un rôle

Vérifiez qu'il a la permission **Gérer les rôles** et que son propre rôle est placé au-dessus du rôle à donner, dans les paramètres du serveur.

### Les commandes slash n'apparaissent pas

Vérifiez que le bot a été invité avec le scope `applications.commands` et que le module concerné est actif, puis redémarrez Discord.

### La connexion avec Discord affiche « redirect_uri »

L'adresse déclarée dans le portail développeur doit être identique à `PUBLIC_URL` suivi de `/auth/callback`, protocole et port compris. Connectez-vous avec le mot de passe de secours, puis ouvrez **Configuration** : la page affiche l'adresse exacte à copier. Voir [Configuration](configuration.md#tableau-de-bord).

### Les alertes Twitch ne partent pas

Twitch demande un Client ID et un Client Secret, à renseigner dans les réglages du module Alertes.

### Pourquoi certains membres voient-ils des commandes en anglais ?

Le nom des commandes suit la langue de Discord de chaque membre : l'anglais pour un Discord en anglais, le français pour tous les autres. Les deux noms lancent la même commande. La [liste](commands.md) donne les noms français.

### Que se passe-t-il si un simple membre ouvre le tableau de bord ?

Sa connexion Discord est refusée, et la tentative apparaît dans la page **Connexions**. Seuls le propriétaire, les administrateurs et l'équipe déclarée dans **Accès** entrent.

### Que devient un module que je coupe ?

Ses commandes et ses automatismes s'arrêtent. Ses réglages et ses données restent : vous les retrouvez en le réactivant.

### Autre problème ?

La page [Résoudre un problème](troubleshooting.md) traite les pannes une par une.

## Données

### Que voient les auteurs du projet ?

Rien. Le bot ne leur envoie aucune donnée.

### Comment un membre efface-t-il ses données ?

Avec `/donnees effacer`. Les sanctions et les tickets sont conservés : voir la page [Confidentialité](privacy.md).

### Où sont mes données ?

Sur votre machine : dans le volume `discordiabot-data` avec Docker, dans `platform/data` avec Python. Pensez à [les sauvegarder](maintenance.md#sauvegarder).
