---
title: "Résoudre un problème"
---

Commencez par la page **Configuration** du tableau de bord : elle vérifie en direct la présence du bot, ses permissions, la place de son rôle, le journal et la connexion Discord. Ensuite, lisez les [journaux](maintenance.md#lire-les-journaux).

## Démarrage

### Le tableau de bord ne s'ouvre pas

1. Testez depuis la machine : `curl -s http://127.0.0.1:8790/health`.
2. Pas de réponse : le bot est arrêté. Regardez `docker compose logs` ou `journalctl -u discordiabot`.
3. Une réponse ici, mais rien depuis un autre ordinateur : le port n'écoute que sur la machine. Voir [Ouvrir le tableau de bord depuis un autre ordinateur](docker.md#acces-reseau).
4. `port is already allocated` : un autre programme utilise le port 8790. Changez `WEB_PORT` dans `.env`.

### Le bot reste hors ligne sur Discord

| Cause | Solution |
|---|---|
| `DISCORD_TOKEN` vide | Remplissez-le, puis relancez avec `docker compose up -d` |
| Jeton refusé | Créez-en un nouveau avec **Reset Token** dans le [portail](discord-app.md) |
| Intents refusés | Activez **Server Members** et **Message Content** dans l'onglet **Bot** |
| Bot absent du serveur | Bouton **Inviter le bot** de la page **Configuration** |
| `GUILD_ID` erroné | Recopiez l'identifiant avec le mode développeur |

Dans tous ces cas, le tableau de bord reste accessible avec le mot de passe de secours.

### J'ai changé `.env`, mais rien ne bouge

Avec Docker, `restart` ne relit pas ce fichier. Lancez `docker compose up -d`. Avec Python, redémarrez le service.

## Connexion au tableau de bord

### Discord affiche « redirect_uri »

L'adresse déclarée dans **OAuth2 > Redirects** doit être identique à `PUBLIC_URL` suivi de `/auth/callback`, au caractère près : `http` ou `https`, nom, port, pas de barre oblique finale. Copiez celle qu'affiche la page **Configuration**, enregistrez dans le portail, puis réessayez.

### « Accès réservé au staff » avec mon compte Discord

La connexion a fonctionné, mais ce compte n'a pas de droits. Le propriétaire ou un administrateur doit associer un rôle ou un membre à des modules dans la page [Accès](dashboard.md#donner-acces-a-lequipe). Une personne absente du serveur est toujours refusée.

### Trop d'essais

Cinq mots de passe faux en 10 minutes bloquent l'adresse pendant 15 minutes. Si toute l'équipe est bloquée d'un coup, `TRUSTED_PROXY` n'est pas renseigné : le bot prend tout le monde pour le proxy.

### La connexion revient sans cesse à l'accueil

`PUBLIC_URL` commence par `https://` alors que vous ouvrez l'adresse en `http://` : le navigateur refuse alors le cookie de session. Ouvrez l'adresse exacte de `PUBLIC_URL`, ou corrigez cette valeur.

## Sur Discord

### Les commandes slash n'apparaissent pas

1. Le bot doit avoir été invité avec le scope `applications.commands`. Vous pouvez rouvrir le lien d'invitation sans l'expulser.
2. Le module doit être actif dans **Extensions**.
3. Redémarrez Discord : il garde l'ancienne liste en mémoire.
4. Vérifiez **Paramètres du serveur > Intégrations** : une commande peut y être limitée à un rôle ou à un salon.

### Le bot ne donne pas un rôle

Il lui faut la permission **Gérer les rôles**, et son propre rôle doit être [au-dessus du rôle à donner](discord-app.md#5-placer-le-role-du-bot). Un rôle géré par une autre intégration ne peut pas être attribué.

### Le bot n'écrit pas dans un salon

Ouvrez les permissions du salon et vérifiez **Voir le salon**, **Envoyer des messages** et **Intégrer des liens** pour le rôle du bot. Les permissions d'un salon privé priment sur celles du serveur.

### Un membre ne reçoit pas les messages privés

Il a sans doute coupé les messages privés venant du serveur. Le bot ne peut pas contourner ce choix ; la sanction, l'annonce ou le rappel est tout de même enregistré.

### L'AutoMod laisse passer un message

Essayez la phrase dans l'onglet **Testeur**. Par défaut, les membres qui ont la permission **Gérer les messages** sont exemptés : testez avec un compte ordinaire. Vérifiez aussi les salons et rôles exemptés du filtre.

### Une commande répond deux fois

Deux copies du bot tournent avec le même jeton, par exemple une installation Python et un conteneur. Arrêtez-en une.

## Modules

### La radio ne démarre pas

Rejoignez d'abord un salon vocal, puis vérifiez les permissions **Se connecter** et **Parler**. Dans l'onglet **Stations**, dépliez la station et testez le flux : une adresse de radio peut changer. Les adresses locales sont toujours refusées.

### Une alerte ne part pas

Regardez l'onglet **Historique** du module Alertes. YouTube et les flux RSS mettent eux-mêmes 5 à 15 minutes à se mettre à jour. Twitch exige un Client ID et un Client Secret valides.

### League of Legends ne met plus rien à jour

Une clé de développement Riot expire au bout de 24 heures. Dans l'onglet **Réglages**, testez la clé, puis demandez une **Personal API Key** sur le portail Riot, qui n'expire pas chaque jour.

### Un salon compteur est en retard

C'est normal : Discord limite les renommages à deux par 10 minutes et par salon.

## Demander de l'aide

Ouvrez une [issue sur GitHub](https://github.com/Aiglenoir77/discordiabot/issues) avec la version utilisée, ce que vous attendiez, ce qui s'est produit et les dernières lignes utiles du journal. Retirez d'abord jetons, mots de passe, identifiants et adresses IP. Une faille de sécurité se signale en privé : voir le fichier `SECURITY.md` du dépôt.
