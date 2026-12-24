# Surveillance

## Sondes disponibles
| URL | Rôle | Réponse saine | Réponse en panne |
|---|---|---|---|
| `https://bot.example.org/health` | vivacité du site public | 200 `{"ok":true}` | pas de réponse / 5xx |
| `https://bot.example.org/ready` | site public prêt (base SQLite répond en < 2 s) | 200 `{"ok":true,"db":true}` | 503 `{"ok":false,"failing":["db"]}` |
| `http://192.0.2.10:8790/health` | vivacité du tableau de bord (compat.) | 200 `{"ok":true,"connected":...}` | pas de réponse |
| `http://192.0.2.10:8790/ready` | tableau de bord prêt (base + bot Discord connecté) | 200 `{"ok":true,"db":true,"bot":true}` | 503 `{"ok":false,"failing":["db","bot"]}` (selon le cas) |

Sans authentification. `/ready` ne renvoie que des noms de contrôles, jamais de détail interne.
`/health` dit « le processus répond » ; `/ready` dit « il fonctionne vraiment » : surveiller `/ready`.

## Uptime Kuma (à configurer à la main)
Pour chaque moniteur : **Add New Monitor**, type **HTTP(s) - Keyword**.

| Nom | URL | Mot-clé attendu | Notes |
|---|---|---|---|
| Site public - health | `https://bot.example.org/health` | `"ok":true` | |
| Site public - ready | `https://bot.example.org/ready` | `"ok":true` | statut 200-299 accepté seulement ; un 503 = panne |
| Tableau de bord - ready | `http://192.0.2.10:8790/ready` | `"ok":true` | réseau local : Kuma doit être sur le LAN |

Réglages communs : intervalle de contrôle **60 s**, tentatives avant alerte **2-3** (évite les fausses alertes lors d'un
redémarrage de `rbot`, qui dure quelques secondes), délai d'expiration 10-15 s, **Upside Down Mode** désactivé.
Pour les URL https : activer « Alerte d'expiration du certificat ».

Notification : **Settings > Notifications > Setup Notification**, type **Discord** (URL de webhook d'un salon d'alertes) ou **Telegram** (token du bot BotFather + chat ID),
cocher « Default enabled » pour l'appliquer aux nouveaux moniteurs.

Page de statut : **Status Pages > New Status Page**, ajouter les trois moniteurs, publier ; ne jamais y mettre d'URL ou
d'IP internes dans les descriptions (le moniteur LAN n'affiche que son nom).

## Lire les journaux (systemd / journald)
Le service `rbot` écrit sur la sortie standard : tout est dans journald (rotation automatique, rien à configurer).
```bash
journalctl -u rbot -f                    # suivre en direct
journalctl -u rbot -n 200 --no-pager     # 200 dernières lignes
journalctl -u rbot --since "1 hour ago"
journalctl -u rbot -p warning --since today   # avertissements et erreurs
systemctl status rbot                    # état, dernier redémarrage
journalctl -u discordiabot-backup.service -n 20  # dernière sauvegarde quotidienne
journalctl --disk-usage                  # place prise par les journaux
```
Quand `/ready` passe en 503 : `"failing":["bot"]` -> bot déconnecté de Discord (chercher `gateway`, `login` dans les
journaux) ; `"failing":["db"]` -> base verrouillée ou disque plein (`df -h`, `journalctl -u rbot -p err`).
