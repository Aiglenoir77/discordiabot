"""Module « Tickets de support » : panneaux, salons privés avec le staff, transcriptions HTML."""
from .module import PublishError, TicketError, TicketsModule

MODULE = TicketsModule

__all__ = ["MODULE", "PublishError", "TicketError", "TicketsModule"]
