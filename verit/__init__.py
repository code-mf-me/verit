"""Verit: verification-first language. Canonical typed AST store, surface text as projection."""
from .errors import VeritError
from .parser import parse_program, parse_expr

__all__ = ["VeritError", "parse_program", "parse_expr"]
__version__ = "0.1.1"
