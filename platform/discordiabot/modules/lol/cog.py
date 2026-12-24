"""Commandes /lol et boucle de suivi (toutes les 10 s, un ou deux membres par passage en tourniquet)."""
from __future__ import annotations

import io
import time
import logging
from typing import TYPE_CHECKING, Any

import discord
from discord import app_commands
from discord.ext import commands, tasks

from . import elo, embeds, logic
from .module import NO_PING, error_text
from .views import TeamsView, team_pairs
from discordiabot.i18n import _, localize_number
from discord.app_commands import locale_str

if TYPE_CHECKING:
    from .module import LolModule

log = logging.getLogger("discordiabot.lol")

ROLE_CHOICES = [app_commands.Choice(name=locale_str(logic.POSITIONS[r]), value=r) for r in logic.ROLES]


class LolCog(commands.Cog, name="League of Legends"):
    lol = app_commands.Group(name="lol", description=locale_str("League of Legends : profils, parties, classement, équipes"),
                             guild_only=True)
    custom = app_commands.Group(name="custom", description=locale_str("Ligue interne : parties personnalisées 5v5"), parent=lol)

    def __init__(self, module: "LolModule"):
        self.module = module
        self.core = module.core

    async def cog_load(self) -> None:
        if not self.loop.is_running():
            self.loop.start()

    async def cog_unload(self) -> None:
        self.loop.cancel()
        await self.module.close()

    # --- boucle -----------------------------------------------------------------------------------
    @tasks.loop(seconds=10)
    async def loop(self) -> None:
        await self.module.tick()  # ne lève jamais

    @loop.before_loop
    async def _wait_ready(self) -> None:
        await self.core.bot.wait_until_ready()

    @loop.error
    async def _on_error(self, error: BaseException) -> None:
        log.error("lol : boucle arrêtée", exc_info=error)

    # --- outils -----------------------------------------------------------------------------------
    async def _guard(self, interaction: discord.Interaction) -> bool:
        if not await self.module.is_enabled():
            await interaction.response.send_message(_("Le module League of Legends est désactivé."), ephemeral=True)
            return False
        return True

    @staticmethod
    async def _reply(interaction: discord.Interaction, content: str | None = None, *, ephemeral: bool = True,
                     **kwargs: Any) -> None:
        kwargs.setdefault("allowed_mentions", NO_PING)
        if interaction.response.is_done():
            await interaction.followup.send(content, ephemeral=ephemeral, **kwargs)
        else:
            await interaction.response.send_message(content, ephemeral=ephemeral, **kwargs)

    async def _target(self, interaction: discord.Interaction, membre: Any, riot_id: str | None):
        member = membre or interaction.user
        target = await self.module.resolve_target(user_id=None if riot_id else member.id, riot_id=riot_id)
        who = (target["row"] or {}).get("display_name") if target.get("row") else None
        if not riot_id:
            who = getattr(member, "display_name", None) or who
        who = who or logic.format_riot_id(target["account"].get("gameName"), target["account"].get("tagLine"))
        return member, target, who

    # --- liaison ----------------------------------------------------------------------------------
    async def _my_accounts(self, interaction: discord.Interaction, current: str,
                           user_id: Any = None) -> list[app_commands.Choice[str]]:
        rows = await self.module.repo.accounts(user_id or interaction.user.id)
        out = []
        for r in rows:
            rid = logic.format_riot_id(r.get("game_name"), r.get("tag_line"))
            text = logic.account_label(r) + (_(" · principal") if r.get("is_main") else "")
            if current.lower() in text.lower():
                out.append(app_commands.Choice(name=text[:100], value=rid[:100]))
        return out[:25]

    @lol.command(name="lier", description=locale_str("Lier un compte Riot (Nom#TAG) à ton profil Discord (jusqu'à 5)"))
    @app_commands.describe(riot_id=locale_str("Ton Riot ID, par exemple Caps#EUW"),
                           etiquette=locale_str("Étiquette facultative du compte, par exemple smurf"))
    async def lier(self, interaction: discord.Interaction, riot_id: str, etiquette: str | None = None) -> None:
        if not await self._guard(interaction):
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            row = await self.module.link(interaction.user.id, riot_id, member=interaction.user,
                                         by="commande /lol lier", label=etiquette)
        except Exception as exc:  # noqa: BLE001
            await self._reply(interaction, f"❌ {error_text(exc)}")
            return
        rank = logic.format_rank(row.get("solo_tier"), row.get("solo_division"), row.get("solo_lp"), emoji=True)
        n = await self.module.repo.count_accounts(interaction.user.id)
        extra = "" if row.get("is_main") else _("\nCompte n° %(n)s ajouté : `/lol principal` pour le rendre principal.", n=n)
        await self._reply(interaction,
                          _("✅ Compte **%(format_riot_id)s** lié (niveau %(v)s, solo : %(rank)s).%(extra)s\nLes récaps de tes parties sont **actifs** par défaut ; pour les couper : `/lol notifications activer:False`.", format_riot_id=logic.format_riot_id(row['game_name'], row['tag_line']), v=row.get('summoner_level') or '?', rank=rank, extra=extra))

    @lol.command(name="principal", description=locale_str("Choisir ton compte Riot principal"))
    @app_commands.describe(riot_id=locale_str("Un de tes comptes liés"))
    async def principal(self, interaction: discord.Interaction, riot_id: str) -> None:
        if not await self._guard(interaction):
            return
        try:
            row = await self.module.find_account(interaction.user.id, riot_id)
            row = await self.module.set_main(interaction.user.id, row["puuid"])
        except Exception as exc:  # noqa: BLE001
            await self._reply(interaction, f"❌ {error_text(exc)}")
            return
        await self._reply(interaction, _("✅ **%(format_riot_id)s** est maintenant ton compte principal (rôle de rang, classement, ligue).", format_riot_id=logic.format_riot_id(row['game_name'], row['tag_line'])))

    @principal.autocomplete("riot_id")
    async def _principal_ac(self, interaction: discord.Interaction, current: str):
        return await self._my_accounts(interaction, current)

    @lol.command(name="delier", description=locale_str("Retirer un de tes comptes Riot liés"))
    @app_commands.describe(riot_id=locale_str("Le compte à retirer (facultatif si tu n'en as qu'un)"))
    async def delier(self, interaction: discord.Interaction, riot_id: str | None = None) -> None:
        if not await self._guard(interaction):
            return
        rows = await self.module.repo.accounts(interaction.user.id)
        if not rows:
            await self._reply(interaction, _("Aucun compte Riot n'est lié à ton profil."))
            return
        try:
            if riot_id:
                target = await self.module.find_account(interaction.user.id, riot_id)
            elif len(rows) == 1:
                target = rows[0]
            else:
                await self._reply(interaction, _("Tu as plusieurs comptes : indique lequel retirer (voir `/lol comptes`)."))
                return
        except Exception as exc:  # noqa: BLE001
            await self._reply(interaction, f"❌ {error_text(exc)}")
            return
        await self.module.unlink(interaction.user.id, member=interaction.user, by="commande /lol delier",
                                 puuid=target["puuid"])
        left = await self.module.repo.get(interaction.user.id)
        tail = (_(" **%(format_riot_id)s** est ton compte principal.", format_riot_id=logic.format_riot_id(left['game_name'], left['tag_line']))
                if left and target.get("is_main") else "")
        await self._reply(interaction, _("✅ Compte **%(format_riot_id)s** délié.%(tail)s", format_riot_id=logic.format_riot_id(target['game_name'], target['tag_line']), tail=tail))

    @delier.autocomplete("riot_id")
    async def _delier_ac(self, interaction: discord.Interaction, current: str):
        return await self._my_accounts(interaction, current)

    @lol.command(name="comptes", description=locale_str("Comptes Riot liés d'un membre, rangs et compte principal"))
    @app_commands.describe(membre=locale_str("Membre (toi par défaut)"))
    async def comptes(self, interaction: discord.Interaction, membre: discord.Member | None = None) -> None:
        if not await self._guard(interaction):
            return
        who = membre or interaction.user
        rows = await self.module.repo.accounts(who.id)
        if not rows:
            await self._reply(interaction, _("Aucun compte Riot lié (`/lol lier Nom#TAG`)."))
            return
        cfg = await self.module.get_config()
        await self._reply(interaction, embed=embeds.accounts_list(getattr(who, "display_name", "membre"), rows,
                                                                  int(cfg.get("max_accounts") or 5)))

    @lol.command(name="recharger", description=locale_str("Administrateurs : recharger l'historique des parties enregistrées"))
    @app_commands.describe(membre=locale_str("Un seul membre (tous par défaut)"))
    async def recharger(self, interaction: discord.Interaction, membre: discord.Member | None = None) -> None:
        if not await self._guard(interaction):
            return
        if not self.module.can_manage(interaction.user):
            await self._reply(interaction, _("Réservé aux modérateurs."))
            return
        started = self.module.start_reload(membre.id if membre else None)
        prog = await self.module.reload_progress(membre.id if membre else None)
        await self._reply(interaction, (_("✅ Rechargement lancé") if started else _("Un rechargement est déjà en cours"))
                          + _(" : %(done)s/%(total)s partie(s). Suivi dans le tableau de bord (Membres liés). Aucune annonce ne sera publiée.", done=prog['done'], total=prog['total']))

    @lol.command(name="importer", description=locale_str("Modérateurs : importer les dernières parties absentes (sans annonce)"))
    @app_commands.describe(membre=locale_str("Un seul membre (tous par défaut)"),
                           nombre=locale_str("Parties par compte (100 par défaut, 200 au maximum)"))
    async def importer(self, interaction: discord.Interaction, membre: discord.Member | None = None,
                       nombre: int = 100) -> None:
        if not await self._guard(interaction):
            return
        if not self.module.can_manage(interaction.user):
            await self._reply(interaction, _("Réservé aux modérateurs."))
            return
        n = self.module.clamp_import(nombre)
        started = self.module.start_import(membre.id if membre else None, n)
        prog = self.module.import_progress()
        await self._reply(interaction, (_("✅ Importation lancée (%(n)s partie(s) par compte)", n=n) if started
                                        else _("Une importation est déjà en cours"))
                          + _(" : %(done)s/%(total)s partie(s). Suivi dans le tableau de bord (Membres liés). Aucune annonce ne sera publiée.", done=prog['done'], total=prog['total']))

    @lol.command(name="notifications", description=locale_str("Activer ou couper les récaps automatiques de tes parties"))
    @app_commands.describe(activer=locale_str("Publier un récap à la fin de chacune de tes parties"))
    async def notifications(self, interaction: discord.Interaction, activer: bool) -> None:
        if not await self._guard(interaction):
            return
        if not await self.module.set_notify(interaction.user.id, activer):
            await self._reply(interaction, _("Lie d'abord ton compte avec `/lol lier Nom#TAG`."))
            return
        cfg = await self.module.get_config()
        where = f"<#{cfg.get('recap_channel')}>" if cfg.get("recap_channel") else _("le salon des récaps")
        await self._reply(interaction, _("✅ Récaps activés : tes prochaines parties seront résumées dans %(where)s.", where=where)
                          if activer else _("✅ Récaps coupés pour tes parties."))

    @lol.command(name="prive", description=locale_str("Masquer ou réafficher ton profil (ou un compte) sur le site public"))
    @app_commands.describe(riot_id=locale_str("Un seul compte (tout ton profil si vide)"))
    async def prive(self, interaction: discord.Interaction, riot_id: str | None = None) -> None:
        if not await self._guard(interaction):
            return
        try:
            puuid = (await self.module.find_account(interaction.user.id, riot_id))["puuid"] if riot_id else None
        except Exception as exc:  # noqa: BLE001
            await self._reply(interaction, f"❌ {error_text(exc)}")
            return
        hidden = await self.module.toggle_private(interaction.user.id, puuid)
        what = _("Compte **%(riot_id)s**", riot_id=riot_id) if riot_id else _("Profil")
        if hidden is None:
            await self._reply(interaction, _("Lie d'abord ton compte avec `/lol lier Nom#TAG`."))
        elif hidden:
            await self._reply(interaction, _("✅ %(what)s masqué : il n'apparaît plus sur le site public du serveur.", what=what))
        else:
            await self._reply(interaction, _("✅ %(what)s visible à nouveau sur le site public du serveur.", what=what))

    @prive.autocomplete("riot_id")
    async def _prive_ac(self, interaction: discord.Interaction, current: str):
        return await self._my_accounts(interaction, current)

    @lol.command(name="postes", description=locale_str("Indiquer tes postes préférés (pour l'équilibreur d'équipes)"))
    @app_commands.describe(principal=locale_str("Poste principal"), secondaire=locale_str("Poste secondaire"))
    @app_commands.choices(principal=ROLE_CHOICES, secondaire=ROLE_CHOICES)
    async def postes(self, interaction: discord.Interaction, principal: app_commands.Choice[str] | None = None,
                     secondaire: app_commands.Choice[str] | None = None) -> None:
        if not await self._guard(interaction):
            return
        roles = [c.value for c in (principal, secondaire) if c is not None]
        if not await self.module.set_roles_pref(interaction.user.id, roles):
            await self._reply(interaction, _("Lie d'abord ton compte avec `/lol lier Nom#TAG`."))
            return
        txt = ", ".join(logic.position_name(r) for r in dict.fromkeys(roles)) or _("aucun (flexible)")
        await self._reply(interaction, _("✅ Postes préférés : %(txt)s.", txt=txt))

    @lol.command(name="duo", description=locale_str("Chercher un partenaire de duo parmi les membres liés"))
    @app_commands.describe(poste=locale_str("Ton poste"), creneau=locale_str("Quand (ex. ce soir 21 h)"), file=locale_str("File de jeu"))
    @app_commands.choices(poste=ROLE_CHOICES, file=[app_commands.Choice(name="Solo/duo", value="solo"),
                                                    app_commands.Choice(name="Flexible", value="flex"),
                                                    app_commands.Choice(name=locale_str("Normale"), value="normal")])
    async def duo(self, interaction: discord.Interaction, poste: app_commands.Choice[str],
                  creneau: str | None = None, file: app_commands.Choice[str] | None = None) -> None:
        if not await self._guard(interaction):
            return
        from .views import DuoAcceptButton
        try:
            req, sugg, ping = await self.module.create_duo(interaction.user.id, poste.value, creneau or "",
                                                           file.value if file else "solo")
        except Exception as exc:  # noqa: BLE001
            await self._reply(interaction, f"❌ {error_text(exc)}")
            return
        cfg = await self.module.get_config()
        channel = await self.module._channel(cfg.get("duo_channel") or interaction.channel_id)
        if channel is None:
            await self._reply(interaction, _("❌ Salon de recherche de duo introuvable."))
            return
        view = discord.ui.View(timeout=None)
        view.add_item(DuoAcceptButton(req["id"]))
        msg = await channel.send(self.module.duo_text(req, sugg, ping), view=view,
                                 allowed_mentions=discord.AllowedMentions(users=[discord.Object(int(u)) for u in ping]))
        await self.core.db.execute("UPDATE lol_duo_requests SET channel_id = ?, message_id = ? WHERE id = ?",
                                   (str(msg.channel.id), str(msg.id), req["id"]))
        await self._reply(interaction, _("✅ Demande publiée : %(jump_url)s", jump_url=msg.jump_url))

    @lol.command(name="duo-notifs", description=locale_str("Être mentionné quand une demande de duo te correspond"))
    @app_commands.describe(activer=locale_str("Recevoir les mentions de recherche de duo"))
    async def duo_notifs(self, interaction: discord.Interaction, activer: bool) -> None:
        if not await self._guard(interaction):
            return
        await self.module.set_duo_notify(interaction.user.id, activer)
        await self._reply(interaction, _("✅ Tu seras mentionné pour les duos compatibles.") if activer
                          else _("✅ Mentions de duo coupées."))

    @commands.Cog.listener()
    async def on_voice_state_update(self, member: discord.Member, before: discord.VoiceState,
                                    after: discord.VoiceState) -> None:
        if before.channel is not None and before.channel != after.channel:
            try:
                await self.module.duo_voice_check(before.channel)
            except Exception:  # noqa: BLE001
                log.exception("lol : vocal duo")

    # --- consultation -----------------------------------------------------------------------------
    @lol.command(name="profil", description=locale_str("Profil League of Legends d'un membre ou d'un Riot ID"))
    @app_commands.describe(membre=locale_str("Membre lié (toi par défaut)"), riot_id=locale_str("Ou un Riot ID, ex. Caps#EUW"),
                           compte=locale_str("Un autre compte du membre (le principal par défaut)"))
    async def profil(self, interaction: discord.Interaction, membre: discord.Member | None = None,
                     riot_id: str | None = None, compte: str | None = None) -> None:
        if not await self._guard(interaction):
            return
        await interaction.response.defer(thinking=True)
        try:
            member = membre or interaction.user
            target = await self.module.resolve_target(user_id=None if riot_id else member.id, riot_id=riot_id,
                                                      account=None if riot_id else compte)
            data = await self.module.profile_data(target)
        except Exception as exc:  # noqa: BLE001
            await self._reply(interaction, f"❌ {error_text(exc)}")
            return
        if not riot_id:
            data["member_name"] = getattr(member, "display_name", None)
            data["member_avatar"] = str(member.display_avatar.url) if getattr(member, "display_avatar", None) else None
        embed = embeds.profile(data, self.module.dd)
        links = await self.module.public_links()
        url = links.player((target.get("row") or {}).get("user_id")) if target.get("row") else None
        if url:
            embed.url = url
        await self._reply(interaction, embed=embed, ephemeral=False, **self.module._link_view([(_("Voir la fiche"), url)]))

    @profil.autocomplete("compte")
    async def _profil_ac(self, interaction: discord.Interaction, current: str):
        who = getattr(interaction.namespace, "membre", None)
        return await self._my_accounts(interaction, current, getattr(who, "id", None))

    # Le groupe /lol est plein (25 sous-commandes, maximum de Discord) : l'analyse est donc une commande de premier niveau,
    # /analyse, au même fonctionnement que /lol profil et /lol partie.
    @app_commands.command(name="analyse", description=locale_str("LoL : analyse de jeu d'un membre (radar, style, point fort, image et lien)"))
    @app_commands.describe(membre=locale_str("Membre lié (toi par défaut)"), periode=locale_str("Nombre de dernières parties analysées"))
    @app_commands.choices(periode=[app_commands.Choice(name=f"{k} dernières parties", value=k) for k in (10, 20, 30)])  # i18n: ok (choix numérique)
    async def analyse(self, interaction: discord.Interaction, membre: discord.Member | None = None,
                      periode: int = 20) -> None:
        if not await self._guard(interaction):
            return
        await interaction.response.defer(thinking=True)
        try:
            member, target, who = await self._target(interaction, membre, None)
            if member.id != interaction.user.id and str(member.id) in await self.module.repo.hidden_ids():
                await self._reply(interaction, _("Ce membre a masqué son profil."))
                return
            res = await self.module.analysis_card(target["puuid"], periode, "all")
        except Exception as exc:  # noqa: BLE001
            await self._reply(interaction, f"❌ {error_text(exc)}")
            return
        if res is None:
            await self._reply(interaction, _("Analyse indisponible : profil masqué ou compte inconnu."))
            return
        pf = res["profile"]
        b = pf["banner"]
        embed = discord.Embed(title=_("Analyse de %(who)s", who=who), color=embeds.CHALLENGE_COLOR)
        embed.set_footer(text=embeds.FOOTER)
        if pf["insufficient"]:
            embed.description = (_("%(games)s partie(s) exploitable(s) sur les %(periode)s dernières : il en faut au moins %(min_games)s pour le radar.", games=pf['games'], periode=periode, min_games=pf['min_games']))
        else:
            embed.description = (_("%(wins)s V · %(losses)s D (%(winrate)s %% de victoires) sur %(games)s parties, KDA %(v)s.", wins=b['wins'], losses=b['losses'], winrate=b['winrate'], games=pf['games'], v=_('parfait') if b['kda'] is None else localize_number(b['kda'])))
            if pf.get("style"):
                embed.add_field(name=_("Style de jeu"), value=pf["style"]["name"], inline=True)
            if pf.get("strong"):
                embed.add_field(name=_("Point fort"), value=f"{pf['strong']['label']} ({pf['strong']['score']}/100)", inline=True)
            if pf.get("weak"):
                embed.add_field(name=_("À travailler"), value=f"{pf['weak']['label']} ({pf['weak']['score']}/100)", inline=True)
        embed.set_image(url="attachment://analyse.png")
        try:  # bilan du coach IA : seulement s'il est déjà en cache (jamais généré ici), compte visible déjà vérifié plus haut
            from . import coach as _coach
            cfg = await self.module.get_config()
            if cfg.get("ai_enabled") and not pf["insufficient"]:
                row = await self.module.repo.ai_latest(_coach.scope_of(target["puuid"], periode, "all", ""))
                if row and time.time() - row["created_at"] < _coach.ollama.settings(cfg)["cache_hours"] * 3600:
                    embed.add_field(name=_("Coach IA"), value=(row["text"][:960] + _("\n*Généré par IA à partir de vos statistiques.*")),
                                    inline=False)
        except Exception:  # noqa: BLE001
            pass
        links = await self.module.public_links()
        uid = (target.get("row") or {}).get("user_id")
        url = links.analysis(uid) if uid else None
        if url:
            embed.url = url
        await self._reply(interaction, embed=embed, ephemeral=False,
                          file=discord.File(io.BytesIO(res["png"]), filename="analyse.png"),
                          **self.module._link_view([(_("Voir l'analyse complète"), url)]))

    # Commande de premier niveau (le groupe /lol est plein) : résumé de la semaine en cours, public comme /analyse.
    @app_commands.command(name="semaine", description=locale_str("LoL : résumé de la semaine de la communauté (bilan, MVP, progressions, soirée)"))
    async def semaine(self, interaction: discord.Interaction) -> None:
        if not await self._guard(interaction):
            return
        await interaction.response.defer(thinking=True)
        try:
            from . import weekly
            from .public import Site  # import tardif : public importe ce module
            site = await Site(self.module).load()
            res = await weekly.load(site)
            W = res["W"]
            if W is None:
                await self._reply(interaction, _("Pas encore de partie suivie : aucune semaine à résumer."))
                return
            cfg = await self.module.get_config()
            ai = await self.module.weekly_ai_text(site, W, cfg, generate=False)  # seulement s'il est déjà en cache
            links = await self.module.public_links(cfg)
            url = f"{links.base}{weekly.BASE}/semaine?s={W['key']}" if links.base and links.profiles else None
            embed = embeds.week_recap(weekly.embed_data(site, W), url, ai)
        except Exception as exc:  # noqa: BLE001
            await self._reply(interaction, f"❌ {error_text(exc)}")
            return
        await self._reply(interaction, embed=embed, ephemeral=False, **self.module._link_view([(_("Voir la semaine"), url)]))

    @lol.command(name="partie", description=locale_str("Dernière partie détaillée d'un membre"))
    @app_commands.describe(membre=locale_str("Membre lié (toi par défaut)"))
    async def partie(self, interaction: discord.Interaction, membre: discord.Member | None = None) -> None:
        if not await self._guard(interaction):
            return
        await interaction.response.defer(thinking=True)
        try:
            _ignore, target, who = await self._target(interaction, membre, None)
            summary, match = await self.module.last_match_full(target)
        except Exception as exc:  # noqa: BLE001
            await self._reply(interaction, f"❌ {error_text(exc)}")
            return
        if not summary:
            await self._reply(interaction, _("Aucune partie récente trouvée pour %(who)s.", who=who))
            return
        embed = embeds.match_detail(summary, who, self.module.dd)
        cfg = await self.module.get_config()
        mid = ((match or {}).get("metadata") or {}).get("matchId") or summary.get("match_id") or ""
        detail = (await self.module.public_links(cfg)).match(mid, [target["puuid"]])
        embeds.add_link(embed, _("Voir le détail de la partie"), detail)
        extra = self.module._link_view([(_("Voir le détail"), detail)])
        png = None
        if match and cfg.get("recap_image", True):
            friend = dict(target.get("row") or {}, puuid=target["puuid"], display_name=who)
            png = await self.module.match_card(match, [friend])
        if png:
            embed.set_image(url="attachment://recap.png")
            await self._reply(interaction, embed=embed, ephemeral=False,
                              file=discord.File(io.BytesIO(png), filename="recap.png"), **extra)
        else:
            await self._reply(interaction, embed=embed, ephemeral=False, **extra)

    @lol.command(name="live", description=locale_str("Partie en cours d'un membre"))
    @app_commands.describe(membre=locale_str("Membre lié (toi par défaut)"))
    async def live(self, interaction: discord.Interaction, membre: discord.Member | None = None) -> None:
        if not await self._guard(interaction):
            return
        await interaction.response.defer(thinking=True)
        try:
            _ignore, target, who = await self._target(interaction, membre, None)
            game = await self.module.live_game(target)
        except Exception as exc:  # noqa: BLE001
            await self._reply(interaction, f"❌ {error_text(exc)}")
            return
        if not game:
            await self._reply(interaction, _("%(who)s n'est pas en partie en ce moment.", who=who), ephemeral=False)
            return
        try:
            ranks = await self.module.live_ranks(game, target["platform"])
        except Exception:  # noqa: BLE001
            ranks = {}
        await self._reply(interaction, embed=embeds.live_detail(game, who, target["puuid"], self.module.dd,
                                                                ranks=ranks), ephemeral=False)

    @lol.command(name="exploits", description=locale_str("Derniers exploits et compteurs (pentas, parties parfaites…)"))
    @app_commands.describe(membre=locale_str("Membre lié (tout le serveur par défaut)"))
    async def exploits(self, interaction: discord.Interaction, membre: discord.Member | None = None) -> None:
        if not await self._guard(interaction):
            return
        uid = membre.id if membre is not None else None
        who = getattr(membre, "display_name", None) or (interaction.guild.name if interaction.guild else _("serveur"))
        data = await self.module.feats_overview(uid)
        await self._reply(interaction, embed=embeds.feats_overview(data, who), ephemeral=False)

    @lol.command(name="badges", description=locale_str("Badges et succès d'un membre"))
    @app_commands.describe(membre=locale_str("Membre lié (toi par défaut)"))
    async def badges(self, interaction: discord.Interaction, membre: discord.Member | None = None) -> None:
        if not await self._guard(interaction):
            return
        member = membre or interaction.user
        if not await self.module.repo.get(member.id):
            await self._reply(interaction, _("Ce membre n'a pas lié de compte Riot (/lol lier)."))
            return
        from . import progress
        stats = await self.module.badge_stats(member.id)
        items = progress.showcase(await self.module.owned_badges(member.id))
        url = (await self.module.public_links()).badges
        embed = embeds.badges_overview(getattr(member, "display_name", "membre"), items, stats)
        embeds.add_link(embed, _("Voir tous les badges"), url)
        await self._reply(interaction, embed=embed, ephemeral=False,
                          **self.module._link_view([(_("Voir les badges"), url)]))

    @lol.command(name="classement", description=locale_str("Classement du serveur (rang solo/duo puis LP)"))
    async def classement(self, interaction: discord.Interaction) -> None:
        if not await self._guard(interaction):
            return
        ranked, unranked = await self.module.leaderboard()
        name = self.module.core.community_name
        home = (await self.module.public_links()).home
        embed = embeds.add_link(embeds.leaderboard(ranked, unranked, name), _("Voir le classement complet"), home)
        await self._reply(interaction, embed=embed, ephemeral=False,
                          **self.module._link_view([(_("Voir le classement"), home)]))

    # --- équilibreur ------------------------------------------------------------------------------
    @lol.command(name="equipes", description=locale_str("Former deux équipes équilibrées (salon vocal ou liste de membres)"))
    @app_commands.describe(salon=locale_str("Salon vocal : prend les membres présents"),
                           membres=locale_str("Ou une liste de mentions : @a @b @c …"))
    async def equipes(self, interaction: discord.Interaction, salon: discord.VoiceChannel | None = None,
                      membres: str | None = None) -> None:
        if not await self._guard(interaction):
            return
        guild = interaction.guild
        people: list[Any] = []
        if salon is None and not membres:
            voice = getattr(getattr(interaction.user, "voice", None), "channel", None)
            salon = voice if isinstance(voice, discord.VoiceChannel) else None
        if salon is not None:
            people = [m for m in salon.members if not m.bot]
        if membres:
            for uid in logic.parse_user_ids(membres):
                m = guild.get_member(uid) if guild else None
                if m and not m.bot and m not in people:
                    people.append(m)
        if not people:
            await self._reply(interaction, _("Indique un salon vocal occupé ou une liste de membres (mentions)."))
            return
        players = await self.module.team_players([(str(m.id), m.display_name) for m in people])
        try:
            solutions = await self.module.balance(players)
        except logic.BalanceError as exc:
            await self._reply(interaction, f"❌ {exc}")
            return
        cfg = await self.module.get_config()
        can_move = bool(cfg.get("team_voice_blue") and cfg.get("team_voice_red") and salon is not None)
        match_id = None
        blue, red = team_pairs(solutions[0])
        if cfg.get("league_enabled", True) and blue and red:
            match_id = await self.module.create_custom_match(blue, red, interaction.user.id)
        view = TeamsView(self.module, solutions, interaction.user.id, can_move=can_move, match_id=match_id)
        embed = embeds.teams(solutions[0], 0, len(solutions))
        if match_id is not None:
            embed.add_field(name=_("Ligue interne"), value=_("Partie n° %(match_id)s : enregistre le résultat après la partie.", match_id=match_id),
                            inline=False)
        await self._reply(interaction, embed=embed, view=view, ephemeral=False)
        if match_id is not None:
            try:
                msg = await interaction.original_response()
                await self.module.set_custom_message(match_id, msg.channel.id, msg.id)
            except discord.HTTPException:
                pass

    # --- ligue interne ----------------------------------------------------------------------------
    @custom.command(name="resultat", description=locale_str("Enregistrer le résultat d'une partie de ligue interne"))
    @app_commands.describe(gagnant=locale_str("Équipe gagnante (ou annuler la partie)"),
                           partie=locale_str("Numéro de la partie (ta dernière partie en attente par défaut)"))
    @app_commands.choices(gagnant=[app_commands.Choice(name=locale_str("🟦 Équipe bleue"), value="blue"),
                                   app_commands.Choice(name=locale_str("🟥 Équipe rouge"), value="red"),
                                   app_commands.Choice(name=locale_str("Annuler la partie"), value="cancel")])
    async def custom_resultat(self, interaction: discord.Interaction, gagnant: app_commands.Choice[str],
                              partie: int | None = None) -> None:
        if not await self._guard(interaction):
            return
        pending = await self.module.pending_matches(50)
        if partie is not None:
            m = await self.module.custom_match(partie)
        else:
            mine = [p for p in pending if p["created_by"] == str(interaction.user.id)]
            m = (mine or (pending if self.module.can_manage(interaction.user) else []) or [None])[0]
        if not m:
            await self._reply(interaction, _("Aucune partie de ligue en attente : lance d'abord `/lol equipes`."))
            return
        if not self.module.can_manage(interaction.user, m["created_by"]):
            await self._reply(interaction, _("Seuls l'organisateur et les modérateurs enregistrent le résultat."))
            return
        try:
            done = await self.module.record_result(m["id"], gagnant.value, by=str(interaction.user.id),
                                                   source="commande")
        except Exception as exc:  # noqa: BLE001
            await self._reply(interaction, f"❌ {error_text(exc)}")
            return
        if gagnant.value == "cancel":
            await self._reply(interaction, _("✅ Partie n° %(id)s annulée.", id=m['id']))
        else:
            await self._reply(interaction, embed=embeds.league_result(done), ephemeral=False)

    @lol.command(name="ligue", description=locale_str("Classement de la ligue interne et tes stats"))
    @app_commands.describe(membre=locale_str("Stats d'un autre membre (toi par défaut)"))
    async def ligue(self, interaction: discord.Interaction, membre: discord.Member | None = None) -> None:
        if not await self._guard(interaction):
            return
        rows = await self.module.league_standings()
        who = membre or interaction.user
        me = await self.module.member_league_stats(who.id)
        url = (await self.module.public_links()).league
        embed = embeds.league_table(rows, elo.season_label(await self.module.active_season()), me)
        embeds.add_link(embed, _("Voir la ligue en ligne"), url)
        await self._reply(interaction, embed=embed, ephemeral=False,
                          **self.module._link_view([(_("Voir la ligue"), url)]))

    # --- défis hebdomadaires ------------------------------------------------------------------------
    @lol.command(name="defis", description=locale_str("Défis de la semaine et ta progression"))
    @app_commands.describe(membre=locale_str("Membre lié (toi par défaut)"))
    async def defis(self, interaction: discord.Interaction, membre: discord.Member | None = None) -> None:
        if not await self._guard(interaction):
            return
        m = self.module
        if not await m.challenges_on():
            await self._reply(interaction, _("Les défis hebdomadaires ne sont pas activés."))
            return
        member = membre or interaction.user
        if not await m.repo.get(member.id):
            await self._reply(interaction, _("Ce membre n'a pas lié de compte Riot (/lol lier)."))
            return
        if member.id != interaction.user.id and str(member.id) in await m.repo.hidden_ids():
            await self._reply(interaction, _("Ce membre a masqué son profil."))
            return
        now = logic.now_ts()
        week = await m.ensure_week(now)
        rows = await m.member_challenges(member.id, week, now)
        e = embeds.challenges_overview(getattr(member, "display_name", "membre"), week, rows,
                                       await m._reward_strings(week), now)
        url = (await m.public_links()).challenges
        embeds.add_link(e, _("Voir la communauté"), url)
        await self._reply(interaction, embed=e, ephemeral=False, **m._link_view([(_("Voir les défis"), url)]))

    @lol.command(name="defis-historique", description=locale_str("Défis des semaines passées et séries de semaines complétées"))
    async def defis_historique(self, interaction: discord.Interaction) -> None:
        if not await self._guard(interaction):
            return
        m = self.module
        if not await m.challenges_on():
            await self._reply(interaction, _("Les défis hebdomadaires ne sont pas activés."))
            return
        hall = [(await m._visible_name(h["user_id"]), h["best"], h["current"]) for h in (await m.challenge_hall())[:5]]
        await self._reply(interaction, embed=embeds.challenges_history(await m.challenge_history(8), hall),
                          ephemeral=False)

    # --- actus : rotation, patch, Clash ------------------------------------------------------------------
    @lol.command(name="rotation", description=locale_str("Champions gratuits de la semaine"))
    async def rotation(self, interaction: discord.Interaction) -> None:
        if not await self._guard(interaction):
            return
        from . import news
        m = self.module
        await interaction.response.defer(thinking=True)
        try:
            cfg = await m.get_config()
            rot, rw = await m.rotation_now(cfg, background=False)
            e = news.rotation_embed(news.rotation_view(rot, m.dd, await m.community_champions()), rw["key"],
                                    rw.get("next_due"), await m.news_links(cfg, "rotation"))
        except Exception as exc:  # noqa: BLE001
            await self._reply(interaction, f"❌ {error_text(exc)}")
            return
        await self._reply(interaction, embed=e, ephemeral=False)

    @lol.command(name="patch", description=locale_str("Dernier patch : notes officielles et résumé des changements"))
    async def patch(self, interaction: discord.Interaction) -> None:
        if not await self._guard(interaction):
            return
        from . import news
        m = self.module
        await interaction.response.defer(thinking=True)
        try:
            p = await m.patch_view(compute=True)
            if not p:
                await self._reply(interaction, _("Aucun patch connu pour l'instant."))
                return
            e = news.patch_embed(p["version"], p["url"], p["summary"], p["yours"], p["notes_ok"])
        except Exception as exc:  # noqa: BLE001
            await self._reply(interaction, f"❌ {error_text(exc)}")
            return
        await self._reply(interaction, embed=e, ephemeral=False)

    @lol.command(name="clash", description=locale_str("Prochain week-end Clash et équipes de la communauté"))
    async def clash(self, interaction: discord.Interaction) -> None:
        if not await self._guard(interaction):
            return
        m = self.module
        await interaction.response.defer(thinking=True)
        try:
            cfg = await m.get_config()
            now = logic.now_ts()
            ws = await m.clash_weekends(now)
            if not ws or (await m.clash_weekends_stale(now)):
                try:
                    await m.clash_refresh(now, cfg, background=False)
                except Exception:  # noqa: BLE001 — on garde ce qui est en base
                    pass
                ws = await m.clash_weekends(now)
            if not ws:
                await self._reply(interaction, _("Aucun tournoi Clash à venir pour l'instant."))
                return
            e, view = await m.clash_message(cfg, ws[0], "info")
        except Exception as exc:  # noqa: BLE001
            await self._reply(interaction, f"❌ {error_text(exc)}")
            return
        await self._reply(interaction, embed=e, ephemeral=False, view=view)
