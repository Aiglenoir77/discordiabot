# Questions fréquentes

## Avant d'installer

### Quand le code sera-t-il disponible ?

Il sera publié sur [GitHub](https://github.com/Aiglenoir77/discordiabot) sous licence AGPL-3.0. Aucune date n'est annoncée. Vous pouvez suivre le dépôt pour être prévenu.

### Existe-t-il une version hébergée ?

Non. Chaque communauté installe son propre bot, et ses données restent chez elle.

### Est-ce payant ?

Non. Il n'y a ni abonnement ni fonction réservée. Vous prenez en charge la machine qui fait tourner le bot.

### Un bot peut-il gérer plusieurs serveurs ?

Non, une installation correspond à un serveur Discord.

### Puis-je le garder à côté d'autres bots ?

Oui. Activez seulement les modules dont vous avez besoin, et évitez que deux bots assurent la même fonction, comme les messages de bienvenue.

## Utilisation

### Le bot ne donne pas un rôle

Vérifiez qu'il a la permission **Gérer les rôles** et que son propre rôle est placé au-dessus du rôle à donner, dans les paramètres du serveur.

### Les commandes slash n'apparaissent pas

Vérifiez que le bot a été invité avec le scope `applications.commands` et que le module concerné est actif, puis redémarrez Discord.

### La connexion avec Discord affiche « redirect_uri »

L'adresse déclarée dans le portail développeur doit être identique à `PUBLIC_URL` suivi de `/auth/callback`, protocole et port compris. Connectez-vous avec le mot de passe de secours, puis ouvrez **Configuration** : la page affiche l'adresse exacte à copier. Voir [Configuration](configuration.md#tableau-de-bord).

### Les alertes Twitch ne partent pas

Twitch demande un Client ID et un Client Secret, à renseigner dans les réglages du module Alertes.

## Données

### Que voient les auteurs du projet ?

Rien. Le bot ne leur envoie aucune donnée.

### Comment un membre efface-t-il ses données ?

Avec `/donnees effacer`. Les sanctions et les tickets sont conservés : voir la page [Confidentialité](privacy.md).
