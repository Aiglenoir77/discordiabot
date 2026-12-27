---
title: "HTTPS et site public"
---

Un reverse proxy est un serveur web placé devant le bot : il reçoit les visiteurs en HTTPS, puis leur transmet les pages. Il est nécessaire dès que le tableau de bord ou le site public sort de votre réseau.

## Tableau de bord et site public : deux portes

| | Tableau de bord | Site public |
|---|---|---|
| Port | 8790 (`WEB_PORT`) | 8791 par convention (`PUBLIC_PORT`) |
| Public | L'équipe, après connexion | Tout le monde, sans connexion |
| Contenu | Tous les réglages | Classements et site League of Legends |
| Exemple d'adresse | `https://bot.example.org` | `https://stats.example.org` |

**Notre conseil** : ne publiez que le site public, et gardez le tableau de bord sur votre réseau local ou derrière un VPN.

## Variables à renseigner

```ini
# Tableau de bord
PUBLIC_URL=https://bot.example.org
# Site public
PUBLIC_PORT=8791
PUBLIC_SITE_URL=https://stats.example.org
# Adresse IP du proxy, vue par le bot
TRUSTED_PROXY=127.0.0.1
```

`TRUSTED_PROXY` accepte plusieurs adresses séparées par des virgules. Seules ces adresses peuvent annoncer au bot l'IP réelle du visiteur. Sans cette valeur, la page **Connexions** montre l'adresse du proxy pour tout le monde, et cinq mots de passe faux bloquent toute l'équipe.

### Quelle adresse mettre dans `TRUSTED_PROXY` ?

| Situation | Valeur |
|---|---|
| Installation Python, proxy sur la même machine | `127.0.0.1` |
| Docker, proxy installé sur la même machine | la passerelle du réseau Docker, voir ci-dessous |
| Proxy sur une autre machine | l'adresse IP de cette machine |

```bash
docker network inspect discordiabot_default --format '{{(index .IPAM.Config 0).Gateway}}'
```

Si le proxy est sur une autre machine, réglez aussi `BIND_ADDRESS` (Docker) ou `WEB_HOST` (Python) sur l'adresse locale du serveur du bot.

## Exemple avec Caddy

Caddy obtient et renouvelle les certificats tout seul. Dans `/etc/caddy/Caddyfile` :

```text
bot.example.org {
    reverse_proxy 127.0.0.1:8790
}

stats.example.org {
    reverse_proxy 127.0.0.1:8791
}
```

Puis `systemctl reload caddy`. Les en-têtes nécessaires sont envoyés par défaut.

## Exemple avec nginx

```nginx
server {
    listen 443 ssl;
    server_name bot.example.org;
    ssl_certificate     /etc/letsencrypt/live/bot.example.org/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/bot.example.org/privkey.pem;

    client_max_body_size 50m;   # envoi de fichiers musicaux

    location / {
        proxy_pass http://127.0.0.1:8790;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

Pour le site public, ajoutez un second bloc `server` avec son nom et le port 8791.

## Vérifier

1. `https://stats.example.org/ready` doit répondre `{"ok":true,"db":true}`.
2. `https://stats.example.org/login` ne doit pas mener au tableau de bord : ce port ne le contient pas.
3. Connectez-vous au tableau de bord, puis ouvrez **Connexions** : votre adresse IP doit apparaître, pas celle du proxy.
4. Si vous utilisez la connexion Discord, ajoutez `https://bot.example.org/auth/callback` dans les **Redirects** du [portail développeur](discord-app.md#connexion-discord).

## Avant d'ouvrir au public

- Le mot de passe fait au moins 12 caractères. Un mot de passe plus faible est refusé dès qu'un site public est actif.
- `PASSWORD_LOGIN=0` ferme l'accès par mot de passe si toute l'équipe passe par Discord. Vérifiez d'abord que cette connexion fonctionne.
- Renseignez l'adresse du site dans les réglages League of Legends : les messages du bot y renverront.
- Lisez la page [Confidentialité](privacy.md) et informez vos membres.
