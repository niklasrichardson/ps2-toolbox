"""Exceptions raised by ps2lookup."""


class Error(Exception):
    """Base class for every ps2lookup error."""


class DataError(Error):
    """The data folder or the lookup index is missing or cannot be read."""
