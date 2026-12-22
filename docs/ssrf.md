# Politique SSRF (requêtes sortantes)

Règle : **le serveur n'appelle que des hôtes fixes ou une URL validée par un garde-fou**. Toute nouvelle requête sortante vers une
adresse saisie par un utilisateur doit passer par l'un des gardes ci-dessous ou en ajouter un testé.

| Module | Destination | Contrôle |
|---|---|---|
| `music` | liens de radios / flux saisis par les membres | `music/netguard.py` : http(s) seulement, pas d'identifiants dans l'URL, ports interdits, noms locaux (`localhost`, `.local`, `.internal`, `.lan`) refusés, **toutes** les adresses résolues doivent être publiques (IPv4 mappées en IPv6 comprises) |
| `lol` (Ollama) | serveur `ollama_url` configuré par l'administrateur | `lol/ollama.py` : une seule destination, adresses interdites filtrées, aucune redirection suivie |
| `lol` (Riot, Data Dragon, notes de patch) | hôtes Riot fixes | URL construites par le code, jamais depuis une saisie |
| `alerts` | API Twitch (hôtes fixes) | idem |
| tableau de bord | API Discord / CDN Discord (hôtes fixes) | idem |

Limites connues : la résolution DNS est contrôlée avant la connexion (une réponse DNS changeante entre le contrôle et la connexion n'est
pas couverte) ; pour un déploiement exposé, ajouter une règle réseau (pare-feu) qui interdit au conteneur d'atteindre les réseaux privés.
