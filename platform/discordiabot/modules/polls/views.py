"""Embed et boutons persistants (DynamicItem) des sondages."""
from __future__ import annotations

from typing import Any

import discord

from discordiabot.modules.rolemenus.logic import parse_emoji

from discordiabot.i18n import _

from . import logic

VOTE_TEMPLATE = r"rbot:poll:(?P<id>\d+):(?P<idx>\d+)"

COLOR_RUNNING = 0x3498DB
COLOR_ENDED = 0x95A5A6


def vote_custom_id(pid: int, index: int) -> str:
    return f"rbot:poll:{pid}:{index}"


def _module(interaction: discord.Interaction):
    core = getattr(interaction.client, "core", None)
    return core.modules.get("polls") if core is not None else None


class PollVoteButton(discord.ui.DynamicItem[discord.ui.Button], template=VOTE_TEMPLATE):
    """Bouton d'option : l'identifiant encode le sondage et l'index de l'option."""

    def __init__(self, pid: int, index: int, *, label: str | None = None,
                 emoji: discord.PartialEmoji | None = None, disabled: bool = False, row: int | None = None):
        super().__init__(discord.ui.Button(
            label=label or None, emoji=emoji, style=discord.ButtonStyle.secondary,
            custom_id=vote_custom_id(pid, index), disabled=disabled,
        ), row=row)
        self.pid = pid
        self.index = index

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match):
        return cls(int(match["id"]), int(match["idx"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        module = _module(interaction)
        if module is not None:
            await module.handle_vote(interaction, self.pid, self.index)


def build_view(poll: dict[str, Any]) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    options = logic.load_options(poll.get("options"))[:logic.MAX_OPTIONS]
    ended = poll.get("status") != "running"
    for i, opt in enumerate(options):
        emoji = parse_emoji(opt.get("emoji"))
        label = (opt.get("label") or "")[:logic.MAX_LABEL] or (None if emoji else _("Option %(n)s", n=i + 1))
        view.add_item(PollVoteButton(int(poll["id"]), i, label=label, emoji=emoji, disabled=ended, row=i // 5))
    return view


def build_embed(poll: dict[str, Any], votes: list[dict[str, Any]]) -> discord.Embed:
    options = logic.load_options(poll.get("options"))
    counts, voters = logic.tally(votes, len(options))
    ended = poll.get("status") != "running"
    show = ended or bool(poll.get("live_results"))
    lines = logic.results_lines(options, counts, show=show, highlight_winner=ended)
    description = "\n\n".join(lines)
    if not show:
        description += _("\n\n🙈 *Les résultats seront affichés à la fin du sondage.*")
    embed = discord.Embed(
        title=("📊 " if not ended else _("📊 [Terminé] ")) + (poll.get("question") or _("Sondage"))[:240],
        description=description[:4096], color=COLOR_ENDED if ended else COLOR_RUNNING,
    )
    infos = [_("Choix multiple") if poll.get("multiple") else _("Choix unique"),
             _("vote anonyme") if poll.get("anonymous") else _("vote public")]
    embed.add_field(name=_("Votants"), value=str(voters))
    ts = logic.unix(poll.get("ended_at_utc") if ended else poll.get("ends_at_utc"))
    if ts:
        embed.add_field(name=_("Terminé") if ended else _("Fin"), value=f"<t:{ts}:R>")
    if poll.get("required_role_id"):
        embed.add_field(name=_("Réservé à"), value=f"<@&{poll['required_role_id']}>")
    if poll.get("created_by"):
        embed.add_field(name=_("Créé par"), value=f"<@{poll['created_by']}>")
    if ended:
        win = logic.winners(options, counts)
        embed.add_field(name=_("Résultat"), value=("🏆 " + " / ".join(win)) if win else _("Aucun vote"), inline=False)
    embed.set_footer(text=_("Sondage #%(id)s", id=poll["id"]) + " · " + " · ".join(infos)
                     + ("" if ended else _(" · clique à nouveau pour retirer ton vote")))
    return embed
