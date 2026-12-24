# DiscordiaBot

Bot Discord communautaire auto-hébergé, avec tableau de bord web. Ce fichier décrit l'exploitation et le développement ; la
présentation et le guide d'installation sont sur [le site](https://aiglenoir77.github.io/discordiabot/).

## 1. Créer le bot Discord dédié
1. https://discord.com/developers/applications → **New Application** (ex. « DiscordiaBot »).
2. Onglet **Bot** : **Reset Token** → copier le token (il ne sera plus affiché).
3. Toujours dans **Bot**, activer les *Privileged Gateway Intents* : **Server Members Intent** et **Message Content Intent**.
4. Onglet **OAuth2 → URL Generator** : scopes `bot` + `applications.commands` ; permissions : Manage Roles,
   Manage Channels, Kick Members, Ban Members, Moderate Members, View Audit Log, View Channels, Send Messages,
   Embed Links, Attach Files, Read Message History, Manage Messages, Use External Emojis, Add Reactions.
   Ouvrir l'URL générée et inviter le bot sur votre serveur Discord.
5. Dans Discord : Paramètres du serveur → Rôles, placer le rôle du bot **au-dessus** de des rôles
   qu'il doit donner (sinon Discord refuse).

## 2. Configurer
```bash
cd /opt/discordiabot/platform
cp .env.example .env && chmod 600 .env
# renseigner DISCORD_TOKEN, DASHBOARD_PASSWORD et SECRET_KEY
```

## 2 bis. Connexion au tableau de bord avec Discord (facultatif)
1. Developer Portal → l'application du bot → **OAuth2** : copier le **Client ID** et **Reset Secret** → copier le
   **Client Secret**.
2. Toujours dans **OAuth2 → Redirects** : ajouter exactement `http://192.0.2.10:8790/auth/callback`
   (= `PUBLIC_URL` + `/auth/callback`), puis enregistrer.
3. Dans `.env` : `DISCORD_CLIENT_ID=…`, `DISCORD_CLIENT_SECRET=…`, `PUBLIC_URL=http://192.0.2.10:8790`, puis
   `systemctl restart discordiabot`.

Fonctionnement : bouton « Se connecter avec Discord » (scopes `identify` + `guilds.members.read`). Le propriétaire du
serveur et les membres Administrateur ont tous les droits ; les autres n'ont que les modules donnés à leurs rôles (ou à
eux) sur la page **Accès au tableau de bord** (`/access`, préréglage : rôle Modérateur). Les rôles sont relus
toutes les 10 min. Le mot de passe `DASHBOARD_PASSWORD` reste un accès de secours avec tous les droits. Chaque action
(POST) est notée avec son auteur dans le journal (`/access#journal`). Sans `DISCORD_CLIENT_ID`/`SECRET`, seul le mot de
passe est proposé.

## 3. Lancer
```bash
.venv/bin/python -m discordiabot.main               # test au premier plan
cp ../deploy/systemd/discordiabot.service.example /etc/systemd/system/discordiabot.service   # chemins et utilisateur à adapter
systemctl daemon-reload && systemctl enable --now discordiabot
journalctl -u discordiabot -f                        # suivre les journaux
```
Tableau de bord : `http://<ip-de-la-machine>:8790`. Sans token, seule l'interface web démarre.

## Publication
Seules les pages `/public/*` sont faites pour Internet ; le tableau de bord reste en réseau local.

| Variable | Rôle |
|---|---|
| `PUBLIC_PORT` | Second serveur (même processus, même bot) qui ne sert que `/public/*`, `/health` minimal et `/static`. Vide = désactivé. Le proxy ne pointe que sur ce port. |
| `PUBLIC_ONLY=1` | Le serveur principal lui-même ne monte aucune route du tableau de bord (tout le reste : 404). |
| `TRUSTED_PROXY` | IP du proxy (liste séparée par des virgules). `X-Forwarded-For` n'est lu (dernière valeur) que si le pair direct en fait partie ; sinon ignoré. |
| `PUBLIC_URL` | URL du **tableau de bord** (LAN, ex. `http://192.0.2.10:8790`) : sert au retour OAuth Discord (`/auth/callback`). En `https://` : cookie `Secure` et HSTS du tableau de bord (comportement historique, inchangé). |
| `PUBLIC_SITE_URL` | URL du **site public** vue par les visiteurs (ex. `https://stats.example.org`). Facultative ; ne concerne que le serveur `PUBLIC_PORT`/`PUBLIC_ONLY`, jamais le tableau de bord ni l'URL OAuth. Voir « HSTS et cookie Secure » ci-dessous. Vide = comportement historique. |
| `PUBLIC_SITE_HSTS_SUBDOMAINS=1` | Ajoute `includeSubDomains` à l'en-tête HSTS du site public (défaut : non ; jamais `preload`). N'activer que si tous les sous-domaines sont servis en HTTPS. |
| `PASSWORD_LOGIN=0` | Désactive la connexion par mot de passe (Discord seul). |

Protections : 120 requêtes/min/IP sur `/public/*` et 20/min sur les routes lourdes (POST, images) → 429 + `Retry-After` ;
connexion bloquée 15 min après 5 échecs en 10 min (par IP) ; mot de passe refusé en mode public s'il est vide ou trop court
ou fait moins de 12 caractères (avertissement en LAN) ; en-têtes CSP, nosniff, Referrer-Policy, X-Frame-Options,
Permissions-Policy ; POST du tableau de bord refusés (403) si `Origin`/`Referer` ne vise pas l'hôte servi (en plus de SameSite=Lax).
Limiteurs en mémoire : remis à zéro au redémarrage.

Exemple `.env` : `PUBLIC_PORT=8791`, `TRUSTED_PROXY=127.0.0.1`, `PUBLIC_SITE_URL=https://bot.exemple.fr`
(garder `PUBLIC_URL` sur l'adresse LAN du tableau de bord, pour OAuth).

### HSTS et cookie Secure du site public
Quand `PUBLIC_SITE_URL` est définie, le site public (port `PUBLIC_PORT`) applique la règle suivante, la plus stricte :
- `Strict-Transport-Security: max-age=31536000` (+ `includeSubDomains` si `PUBLIC_SITE_HSTS_SUBDOMAINS=1`) **seulement
  si** `PUBLIC_SITE_URL` est en `https://` **et** que la requête est réellement arrivée en HTTPS : soit vue en `https` par
  le serveur, soit transmise par un pair direct listé dans `TRUSTED_PROXY` avec `X-Forwarded-Proto: https`. Un client
  quelconque ne peut pas forcer l'en-tête (ignoré hors proxy de confiance).
- Le cookie de session `discordiabot_session` reçoit `Secure` dans les mêmes conditions (seulement sur les réponses arrivées en HTTPS).
- Le contrôle d'origine des POST accepte l'hôte de `PUBLIC_SITE_URL`.
- L'accès direct en http (`http://192.0.2.10:8791`) continue de fonctionner : pas de redirection forcée, pas de HSTS,
  cookie sans `Secure`.
Le tableau de bord (port 8790) n'est pas modifié : HSTS/`Secure` seulement si `PUBLIC_URL` est en `https://`.
Checklist : proxy HTTPS en place et certificat valide -> `TRUSTED_PROXY` = IP du proxy -> le proxy envoie
`X-Forwarded-Proto https` -> `PUBLIC_SITE_URL=https://...` -> redémarrer `discordiabot` -> `curl -sI https://<site>/health | grep -i strict`
(présent) et `curl -sI http://<ip-lan>:8791/health | grep -i strict` (absent).

### Sondes `/health` et `/ready`
Sans authentification, sur le tableau de bord et sur le site public. `/health` : vivacité du processus (inchangé).
`/ready` : vérité réelle, base SQLite (`SELECT 1`, délai 2 s) et, sur le tableau de bord, bot Discord connecté ->
`200 {"ok":true,...}` ou `503 {"ok":false,"failing":["db"|"bot"]}` (noms de contrôles, aucun détail interne).
Mise en place de la surveillance : [../docs/monitoring.md](../docs/monitoring.md).

Nginx (ne publie que `/public/`) :
```nginx
server {
    listen 443 ssl http2;
    server_name bot.exemple.fr;
    # ssl_certificate ... ;
    location /public/ {
        proxy_pass http://127.0.0.1:8791;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $remote_addr;   # écrase toute valeur fournie par le client
        proxy_set_header X-Forwarded-Proto https;
    }
    location = /static/style.css { proxy_pass http://127.0.0.1:8791; }
    location = /static/fluid.js  { proxy_pass http://127.0.0.1:8791; }
    location /static/fonts/      { proxy_pass http://127.0.0.1:8791; }
    location / { return 404; }
}
```
Caddy :
```caddy
bot.exemple.fr {
    @pub path /public/* /static/style.css /static/fluid.js /static/fonts/*
    handle @pub {
        reverse_proxy 127.0.0.1:8791
    }
    handle {
        respond 404
    }
}
```
Checklist : [ ] `PUBLIC_PORT` défini, port non ouvert sur le pare-feu/NAT (seul le proxy y accède) ;
[ ] `TRUSTED_PROXY` = IP du proxy ; [ ] proxy en HTTPS, ne transmet que `/public/` et les statiques ;
[ ] `PUBLIC_URL` en `https://` ; [ ] port 8790 jamais redirigé vers Internet ;
[ ] `SECRET_KEY` fixe et `DASHBOARD_PASSWORD` ≥ 12 caractères (ou `PASSWORD_LOGIN=0`) ;
[ ] tester `curl -I https://bot.exemple.fr/login` → 404 et `/public/levels` → 200.

## Développement
```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
```
Ajouter un module : créer `discordiabot/modules/<nom>/__init__.py` exposant `MODULE` (voir `discordiabot/modules/base.py`).

## Traductions (i18n)

Le français est la langue source : le texte français du code sert d'identifiant (`msgid`) et il n'existe pas de catalogue `fr`.
L'anglais (`en`) est le catalogue de référence, toujours complet. Langue du serveur : réglage « Langue du serveur » de la page
`/access`, sinon `DEFAULT_LOCALE` (défaut `fr`). Sur le web, chaque visiteur peut changer de langue (`?lang=en`, mémorisé dans le cookie
`discordiabot_lang`) ; à défaut, `Accept-Language` puis la langue du serveur sont utilisés.

- Python : `from discordiabot.i18n import _` puis `_("Texte français")` ; avec variables `_("Bonjour %(nom)s", nom=x)`. Un `%` littéral s'écrit `%%`.
- Gabarits : `{{ _("Texte") }}` ou `{% trans name=user %}Salut {{ name }}{% endtrans %}`.
- Un catalogue par composant : `discordiabot/locales/` (domaine `core`) et `<dossier du module>/locales/` (domaine = nom du module).
  Fichiers : `<domaine>.pot` (généré), `<langue>/LC_MESSAGES/<domaine>.po` (à traduire). Aucun fichier compilé n'est nécessaire.
- Outil : `python scripts/i18n.py extract|update [--init xx]|check [--require en]|lint`. `check` (lancé par la CI) échoue si un `.pot` est périmé,
  si `en` est incomplet ou si les `%(variables)s` ne correspondent pas. `lint` échoue si un module traduit (dossier `locales/`) contient
  encore du texte français hors de `_()` (Python et gabarits) ; une valeur technique à garder telle quelle porte le commentaire `# i18n: ok`.
- **Les msgids des gabarits sont du HTML de confiance** : y écrire `&amp;`, `&lt;#id&gt;` (un `<` ou un `&` brut ressortirait non échappé) ;
  un `%` littéral s'y double (`%%`) ; dans `{% trans %}` les variables s'écrivent `{{ nom }}`.
- Commandes slash : noms, descriptions, `describe`, `rename` et noms de `Choice` s'écrivent avec `app_commands.locale_str("…")` (c'est ce que
  l'extracteur voit) ; le traducteur lit les mêmes catalogues. Un nom traduit invalide (majuscule, espace, plus de 32 caractères) est ignoré.
- Dans un module : `title`, `description` et les textes de `default_config` sont des `lazy_gettext("…")` (traduits à l'affichage ; le
  `default_config` est enregistré dans la langue du serveur via `resolved_default_config()`).
  Réponse éphémère à un membre : `with self.member_locale(interaction): …` (langue du client Discord, sinon celle du serveur).
  Message publié, log du personnel, raison du journal d'audit Discord : `with self.server_locale(): …`. Les logs techniques (`log.*`),
  docstrings et commentaires restent en français.

## Sauvegardes
Timer systemd `discordiabot-backup.timer` (tous les jours à 04:17, exemples dans `deploy/systemd/`) → `data/backups/discordiabot-AAAAMMJJ-HHMMSS.db.gz`, 14 conservées.
Sauvegarde manuelle : `.venv/bin/python scripts/backup.py`. Restauration : `systemctl stop discordiabot`,
`gunzip -c data/backups/<fichier> > data/discordiabot.db`, `systemctl start discordiabot`.

## Valeurs propres à votre serveur (instance.json)

Les IDs de salons et de rôles Discord ne sont jamais codés en dur. Copiez `platform/instance.example.json` en `platform/instance.json` (ignoré par git) et renseignez vos IDs : ils servent de valeurs initiales aux modules (la configuration enregistrée depuis le tableau de bord prime toujours). Une variable `INSTANCE_<CLE>` prime sur le fichier ; `INSTANCE_FILE` change son emplacement.

## Modules tiers

Un module est une classe `Module` (voir `discordiabot/api.py`, le seul point d'entrée stable) exposée par `MODULE = MaClasse`.
Deux voies de chargement, après les modules internes :

1. **Dossier** : `DISCORDIABOT_EXTRA_MODULES=/data/modules` (plusieurs dossiers séparés par `:`) ; chaque sous-dossier avec un `__init__.py`
   est chargé sous l'espace `discordiabot_ext.<nom>`.
2. **Entry point pip** : groupe `discordiabot.modules`.

Règles : un module tiers est **désactivé par défaut**, ne remplace pas un module interne (sauf `DISCORDIABOT_ALLOW_OVERRIDE=1`),
doit déclarer un `name` (`[a-z0-9_]{2,32}`), une `version` semver, un `requires_core` compatible avec `discordiabot.__version__` et
préfixer ses tables par `<nom>_`. `DISCORDIABOT_ALLOWED_MODULES` (noms séparés par des virgules) restreint la liste. Chaque module tiers est
journalisé avec l'empreinte SHA-256 de son fichier. **Un module tiers s'exécute dans le processus du bot avec tous ses droits
(jeton, base, fichiers, réseau) : n'installez que du code audité.** Un module qui échoue au chargement, au démarrage ou au montage
de ses routes est ignoré sans bloquer le bot.


Un module complet et minimal (commande slash, page web, table, migration, entry point pip) est fourni dans
`examples/hello/` ; `discordiabot.testing.make_core(tmp_path, [MaClasse])` crée un `Core` de test sans connexion Discord.

### Migrations de schéma

`schema` décrit l'état initial (version 0) ; les évolutions vont dans `migrations`, une liste ordonnée d'étapes : une chaîne SQL
(plusieurs instructions permises) ou une fonction `async def (conn)` (ne pas appeler `commit`). La version d'un module est le nombre
d'étapes appliquées (table `module_schema`). Ne modifiez jamais une étape publiée : ajoutez-en une à la fin.

```python
class MonModule(Module):
    name = "mon_module"
    schema = "CREATE TABLE IF NOT EXISTS mon_module_notes (id INTEGER PRIMARY KEY);"
    migrations = ("ALTER TABLE mon_module_notes ADD COLUMN titre TEXT NOT NULL DEFAULT '';",)
```

Au démarrage : sauvegarde de la base (`data/backups/pre-migration-<module>-<date>.db`) avant la première étape en attente, puis chaque
étape dans sa transaction (échec = annulation de l'étape et module ignoré). Une base plus récente que le module est refusée.
Pas de retour arrière automatique : restaurez la sauvegarde. Pour un module tiers, les tables des étapes SQL doivent aussi être
préfixées par `<nom>_` (les fonctions Python ne sont pas contrôlées).
