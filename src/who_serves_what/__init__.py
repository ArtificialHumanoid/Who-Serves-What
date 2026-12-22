"""Compare model results by task and discover hosts for compatible adapters."""

from . import coreweave, fireworks, providers, rankings, rates
from ._sources import CollectionError

__all__ = [
    "CollectionError",
    "coreweave",
    "fireworks",
    "providers",
    "rankings",
    "rates",
]
