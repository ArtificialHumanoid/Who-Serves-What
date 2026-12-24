"""Compare model results by task and discover hosts for compatible adapters."""

from . import (
    artificial_analysis,
    coreweave,
    fireworks,
    providers,
    published_tables,
    rankings,
    rates,
    refresh,
    watch,
)
from ._sources import CollectionError

__all__ = [
    "CollectionError",
    "artificial_analysis",
    "coreweave",
    "fireworks",
    "providers",
    "published_tables",
    "rankings",
    "rates",
    "refresh",
    "watch",
]
