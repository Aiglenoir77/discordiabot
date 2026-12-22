"""Module « Sessions de jeu » : planification de parties avec inscriptions, liste d'attente et rappels."""
from .module import SessionError, SessionsModule

MODULE = SessionsModule

__all__ = ["MODULE", "SessionError", "SessionsModule"]
