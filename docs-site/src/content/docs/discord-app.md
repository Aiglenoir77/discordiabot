---
title: "Créer l'application Discord"
---

Discord demande de déclarer chaque bot sur son portail développeur. Comptez une dizaine de minutes. À la fin, vous aurez un **jeton**, un **identifiant de serveur** et un bot présent sur votre serveur.

## 1. Créer l'application

1. Ouvrez le [portail développeur](https://discord.com/developers/applications) avec le compte Discord qui gardera la main sur le bot.
2. Cliquez sur **New Application**, donnez-lui un nom, puis validez. Ce nom devient celui du bot sur le serveur.
3. Dans **General Information**, ajoutez une icône et une description si vous le souhaitez.

## 2. Récupérer le jeton

1. Ouvrez l'onglet **Bot**.
2. Cliquez sur **Reset Token**, puis copiez le jeton. Discord ne l'affiche qu'une seule fois.
3. Collez-le dans votre fichier `.env`, à la ligne `DISCORD_TOKEN=`.

:::danger[Le jeton est un mot de passe]
Qui le possède contrôle votre bot. Ne le collez ni dans un salon, ni dans une capture, ni dans un ticket GitHub. S'il a été vu, cliquez de nouveau sur **Reset Token** : l'ancien cesse aussitôt de fonctionner. Mettez le nouveau dans `.env` et relancez le bot.
:::

## 3. Activer les intents

Toujours dans l'onglet **Bot**, section **Privileged Gateway Intents**, activez :

| Intent | Pourquoi |
|---|---|
| **Server Members** | Arrivées et départs, rôles, anniversaires, accès au tableau de bord |
| **Message Content** | AutoMod, commandes à préfixe, journal des messages |

L'intent **Presence** n'est pas nécessaire. Enregistrez avec **Save Changes**. Sans ces deux intents, Discord refuse la connexion du bot.

## 4. Inviter le bot

Le plus simple est de démarrer DiscordiaBot, puis d'ouvrir la page **Configuration** du tableau de bord : le bouton **Inviter le bot** contient déjà les bonnes permissions, calculées d'après les modules actifs.

Pour créer le lien à la main, ouvrez **OAuth2**, puis **URL Generator** :

1. cochez les scopes `bot` et `applications.commands` ;
2. cochez les permissions utiles, d'après le tableau ci-dessous ;
3. ouvrez le lien obtenu et choisissez votre serveur. Il faut y avoir la permission **Gérer le serveur**.

<a id="permissions"></a>

## Permissions par module
Toutes les installations ont besoin de quatre permissions : **Voir les salons**, **Envoyer des messages**, **Intégrer des liens** et **Voir les anciens messages**. Le reste dépend de ce que vous activez.

| Module | Permissions supplémentaires |
|---|---|
| AutoMod et Modération | Gérer les messages, Exclure temporairement des membres, Expulser des membres, Bannir des membres |
| Niveaux, Anniversaires, Règlement, Bienvenue, League of Legends | Gérer les rôles |
| Rôles en libre-service | Gérer les rôles, Ajouter des réactions |
| Journal | Voir les logs du serveur |
| Sessions de jeu | Gérer les salons, Créer des fils publics |
| Vocaux temporaires | Gérer les salons, Gérer les rôles, Déplacer des membres |
| Tickets | Gérer les salons, Gérer les rôles, Joindre des fichiers |
| Musique et radios | Se connecter, Parler |

Évitez la permission **Administrateur** : aucun module ne la demande, et elle rend une fuite du jeton bien plus grave.

## 5. Placer le rôle du bot

Discord interdit à un bot de donner un rôle placé au-dessus du sien. Dans **Paramètres du serveur > Rôles**, faites glisser le rôle du bot au-dessus de tous ceux qu'il doit gérer : rôle Membre, récompenses de niveaux, rôles en libre-service, rôles de rang.

## 6. Trouver l'identifiant du serveur

1. Dans Discord, ouvrez **Paramètres utilisateur > Avancés** et activez le **mode développeur**.
2. Faites un clic droit sur le nom de votre serveur, puis **Copier l'identifiant du serveur**.
3. Collez ce nombre dans `.env`, à la ligne `GUILD_ID=`.

<a id="connexion-discord"></a>

## 7. Connexion au tableau de bord avec Discord, facultatif
Chaque membre de l'équipe peut se connecter avec son compte Discord, sans mot de passe partagé.

1. Dans le portail, ouvrez **OAuth2** et copiez **Client ID** et **Client Secret** dans `.env` :

    ```ini
    DISCORD_CLIENT_ID=identifiant-de-l-application
    DISCORD_CLIENT_SECRET=secret-de-l-application
    PUBLIC_URL=http://192.0.2.10:8790
    ```

2. `PUBLIC_URL` est l'adresse que vous tapez dans le navigateur, sans barre oblique finale.
3. Dans **Redirects**, ajoutez exactement `PUBLIC_URL` suivi de `/auth/callback`. Ici : `http://192.0.2.10:8790/auth/callback`.
4. Enregistrez, puis relancez le bot.

La page **Configuration** affiche l'adresse exacte à copier et vérifie que Discord la connaît.

Suite : [installer avec Docker](docker.md) ou [installer avec Python](getting-started.md).
