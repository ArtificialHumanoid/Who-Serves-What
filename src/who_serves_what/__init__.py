"""Compare model results by task and discover hosts for compatible adapters."""

from . import (
    access,
    artificial_analysis,
    benchmarks,
    coreweave,
    coverage,
    fireworks,
    plans,
    pricing,
    providers,
    published_tables,
    rankings,
    rates,
    refresh,
    sql,
    terms,
    watch,
)
from ._sources import CollectionError

__all__ = [
    "CollectionError",
    "access",
    "artificial_analysis",
    "benchmarks",
    "coreweave",
    "coverage",
    "fireworks",
    "plans",
    "pricing",
    "providers",
    "published_tables",
    "rankings",
    "rates",
    "refresh",
    "sql",
    "terms",
    "watch",
]
