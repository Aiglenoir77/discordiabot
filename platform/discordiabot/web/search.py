"""Index de recherche rapide du tableau de bord (modules, onglets et réglages)."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from discordiabot.i18n import _
from discordiabot.web import auth, icons, nav

if TYPE_CHECKING:
    from discordiabot.core import Core


def _entry(title: str, hint: str, url: str, glyph: str = "", emoji: str = "", keywords: str = "") -> dict[str, str]:
    return {
        "title": title,
        "hint": hint,
        "url": url,
        "path": icons.ICONS.get(glyph, ""),
        "emoji": emoji,
        "keywords": keywords,
    }


def _module_entries(module: Any) -> list[dict[str, str]]:
    """Entrées directes vers les onglets et réglages clés d'un module actif."""
    t = str(module.title)
    g = getattr(module, "glyph", "")
    e = getattr(module, "icon", "")
    name = module.name

    def sub(title: str, url: str, kw: str = "", glyph: str = "") -> dict[str, str]:
        return _entry(title, t, url, glyph or g, e, kw)

    table: dict[str, list[dict[str, str]]] = {
        "logs": [
            sub(_("Événements du journal"), "/modules/logs#evenements", "logs historique événements filtre"),
            sub(_("Salons du journal"), "/modules/logs#reglages", "logs salons catégories ignorés"),
        ],
        "moderation": [
            sub(_("Historique de modération"), "/modules/moderation#historique", "avertissements sanctions casier"),
            sub(_("Ajouter un avertissement ou une sanction"), "/modules/moderation#ajouter", "warn mute ban kick sanction"),
            sub(_("Sanctions automatiques"), "/modules/moderation#reglages", "escalade seuil durée mute ban"),
        ],
        "automod": [
            sub(_("Filtres AutoMod"), "/modules/automod#filtres", "spam liens invitations majuscules mentions"),
            sub(_("Mots interdits et dictionnaires"), "/modules/automod#mots", "insultes dictionnaire haine arnaque"),
            sub(_("Testeur AutoMod"), "/modules/automod#testeur", "tester message filtre"),
            sub(_("Journal AutoMod"), "/modules/automod#journal", "détections suppressions"),
        ],
        "rules": [
            sub(_("Règlement et rôle accepté"), "/modules/rules#reglement", "règlement charte accepter rôle"),
            sub(_("Validations du règlement"), "/modules/rules#validations", "membres validés accepté"),
        ],
        "welcome": [
            sub(_("Message d'arrivée"), "/modules/welcome#arrivee", "bienvenue arrivée image carte"),
            sub(_("Message de départ"), "/modules/welcome#depart", "départ au revoir"),
            sub(_("Message privé de bienvenue"), "/modules/welcome#prive", "message privé mp"),
            sub(_("Rôles automatiques à l'arrivée"), "/modules/welcome#roles", "autorole rôle automatique"),
        ],
        "levels": [
            sub(_("Classement XP"), "/modules/levels#classement", "niveaux xp classement podium"),
            sub(_("XP boostée"), "/modules/levels#outils", "multiplicateur événement boost xp"),
            sub(_("Gains d'XP et annonces"), "/modules/levels#reglages", "xp message vocal niveau"),
            sub(_("Rôles récompenses et carte de rang"), "/modules/levels#recompenses", "carte de rang récompense rôle niveau", "star"),
            sub(_("Remise à zéro des niveaux"), "/modules/levels#zone-dangereuse", "reset remettre à zéro xp"),
        ],
        "economy": [
            sub(_("Portefeuilles des membres"), "/modules/economy#membres", "soldes pièces membre ajuster"),
            sub(_("Boutique et articles"), "/modules/economy#boutique", "boutique articles rôle couleur", "cart"),
            sub(_("Gains et simulateur"), "/modules/economy#gains", "daily work gains monnaie taxe"),
            sub(_("Mini-jeux et défi du jour"), "/modules/economy#jeux", "blackjack machine à sous dés pile face duel"),
            sub(_("Banque de questions du défi"), "/modules/economy#questions", "quiz question défi du jour"),
        ],
        "giveaways": [
            sub(_("Giveaways en cours"), "/modules/giveaways#encours", "concours tirage"),
            sub(_("Nouveau giveaway"), "/modules/giveaways#nouveau", "lancer créer concours"),
            sub(_("Historique des giveaways"), "/modules/giveaways#historique", "terminés gagnants relancer"),
            sub(_("Réglages des giveaways"), "/modules/giveaways#reglages", "salon par défaut"),
        ],
        "polls": [
            sub(_("Sondages"), "/modules/polls#sondages", "votes questions"),
            sub(_("Nouveau sondage"), "/modules/polls#nouveau", "créer poser question"),
            sub(_("Réglages des sondages"), "/modules/polls#reglages", "everyone salon par défaut"),
        ],
        "birthdays": [
            sub(_("Calendrier des anniversaires"), "/modules/birthdays#calendrier", "anniversaire calendrier mois"),
            sub(_("Ajouter un anniversaire"), "/modules/birthdays#ajouter", "anniversaire date membre"),
            sub(_("Annonce et rôle d'anniversaire"), "/modules/birthdays#reglages", "anniversaire heure annonce rôle message"),
        ],
        "customcmds": [
            sub(_("Commandes personnalisées"), "/modules/customcmds#commandes", "slash préfixe commande"),
            sub(_("Créer une commande personnalisée"), "/modules/customcmds/new", "nouvelle commande"),
            sub(_("Préfixe et refus"), "/modules/customcmds#reglages", "préfixe permission délai"),
        ],
        "embeds": [
            sub(_("Modèles d'embeds"), "/modules/embeds#modeles", "embed message modèle"),
            sub(_("Créer un message embed"), "/modules/embeds/new", "nouveau message embed"),
            sub(_("Publications d'embeds"), "/modules/embeds#publications", "messages publiés modifier"),
        ],
        "scheduler": [
            sub(_("Messages programmés"), "/modules/scheduler#messages", "annonce planifiée récurrente"),
            sub(_("Créer un message programmé"), "/modules/scheduler/new", "nouveau message planifié"),
            sub(_("Historique des envois programmés"), "/modules/scheduler#historique", "envois statut"),
            sub(_("Réglages des messages programmés"), "/modules/scheduler#reglages", "rattrapage retard"),
        ],
        "alerts": [
            sub(_("Abonnements YouTube, Twitch et RSS"), "/modules/alerts#abonnements", "youtube twitch rss stream vidéo"),
            sub(_("Clés Twitch et intervalle des alertes"), "/modules/alerts#reglages", "twitch client secret intervalle"),
        ],
        "tempvoice": [
            sub(_("Hubs vocaux"), "/modules/tempvoice#hubs", "salon vocal temporaire hub"),
            sub(_("Salons temporaires actifs"), "/modules/tempvoice#salons", "salons ouverts fermer"),
            sub(_("Réglages des salons temporaires"), "/modules/tempvoice#reglages", "délai limites transfert"),
        ],
        "tickets": [
            sub(_("Tickets ouverts"), "/modules/tickets#ouverts", "ticket support demande"),
            sub(_("Panneaux de tickets"), "/modules/tickets#panneaux", "panneau catégories"),
            sub(_("Réglages des tickets"), "/modules/tickets#reglages", "transcription délai"),
        ],
        "sessions": [
            sub(_("Sessions de jeu prévues"), "/modules/sessions#prevues", "session jeu événement"),
            sub(_("Créer une session"), "/modules/sessions/new", "nouvelle session"),
            sub(_("Jeux enregistrés"), "/modules/sessions#jeux", "jeux"),
            sub(_("Réglages des sessions"), "/modules/sessions#reglages", "rappel"),
        ],
        "music": [
            sub(_("Lecteur et file d'attente"), "/modules/music#lecteur", "musique lecture file pause"),
            sub(_("Stations de radio"), "/modules/music#stations", "radio flux", "radio"),
            sub(_("Bibliothèque audio"), "/modules/music#bibliotheque", "bibliothèque mp3 audio", "disc"),
            sub(_("Rôle DJ, volume et mode 24/7"), "/modules/music#reglages", "rôle dj volume 24/7 liens radio"),
        ],
        "stats": [
            sub(_("Graphiques d'activité"), "/modules/stats#activite", "statistiques graphiques membres messages vocal"),
            sub(_("Classements d'activité"), "/modules/stats#classements", "top salons membres"),
            sub(_("Salons compteurs"), "/modules/stats#compteurs", "compteur salon vocal membres", "hash"),
            sub(_("Rétention des statistiques"), "/modules/stats#reglages", "conservation jours intervalle"),
        ],
        "lol": [
            sub(_("Membres liés et masqués"), "/modules/lol#membres", "lol riot compte lier privé"),
            sub(_("Suivi en direct et rôles de rang"), "/modules/lol#suivi", "suivi direct rang rôle actus"),
            sub(_("Ligue interne et défis"), "/modules/lol#competition", "ligue équilibreur défis"),
            sub(_("Coach IA et maintenance LoL"), "/modules/lol#reglages", "ollama ia rattrapage"),
        ],
    }
    return table.get(name, [])


def items(core: "Core", allowed: set[str], enabled: set[str], user: dict[str, Any] | None) -> list[dict[str, str]]:
    """Construit la liste ordonnée des raccourcis visibles par l'utilisateur courant."""
    is_mgr = auth.is_manager(user)
    out: list[dict[str, str]] = [
        _entry(_("Accueil"), _("Tableau de bord"), "/", "home", "", "accueil home résumé tâches à traiter"),
        _entry(_("Extensions"), _("Administration"), "/extensions", "puzzle", "", "modules activer désactiver"),
        _entry(_("Nouveautés et changelog"), _("Plateforme"), "/changelog", "tag", "", "changelog versions mises a jour nouveautes semver"),
    ]
    admin = _("Administration")
    if is_mgr or "moderation" in allowed:
        out.append(_entry(_("Membres du serveur"), admin, "/members", "users", "", "membres connectes en ligne vocal expulser bannir kick ban"))
    if is_mgr:
        out.extend([
            _entry(_("Configuration"), admin, "/setup", "sliders", "", "première configuration bot discord"),
            _entry(_("Nom de la communauté"), admin, "/setup", "sliders", "", "nom serveur titre"),
            _entry(_("Accès au tableau de bord"), admin, "/access", "lock", "", "permissions rôles accès modérateur"),
            _entry(_("Langue du serveur"), admin, "/access", "lock", "", "langue français anglais défaut"),
            _entry(_("Journal de l'équipe"), admin, "/access#journal", "lock", "", "audit historique modifications"),
            _entry(_("Connexions"), admin, "/logins", "door", "", "ip proxy refusées historique"),
            _entry(_("Page publique de la communauté"), admin, "/community", "globe", "", "vitrine public sessions classement invitation"),
        ])

    shown = [m for m in core.modules.values() if m.name in allowed]
    for sec in nav.sections(shown):
        sec_label = str(sec.label)
        for m in sec.modules:
            is_on = m.name in enabled
            hint = sec_label if is_on else _("%(section)s · inactif", section=sec_label)
            out.append(_entry(
                str(m.title),
                hint,
                f"/modules/{m.name}",
                getattr(m, "glyph", ""),
                getattr(m, "icon", ""),
                str(getattr(m, "description", "")),
            ))
    for sec in nav.sections(m for m in shown if m.name in enabled):
        for m in sec.modules:
            out.extend(_module_entries(m))
    return out
