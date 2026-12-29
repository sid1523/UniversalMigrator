"""Exceptions shared by every engine."""


class Unsupported(ValueError):
    """The input is outside what a route can migrate without guessing."""
