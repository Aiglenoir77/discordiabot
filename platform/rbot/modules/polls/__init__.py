"""Module « Sondages » : sondages à boutons persistants, résultats en direct ou à la fin."""
from .module import PollError, PollsModule

MODULE = PollsModule

__all__ = ["MODULE", "PollError", "PollsModule"]
