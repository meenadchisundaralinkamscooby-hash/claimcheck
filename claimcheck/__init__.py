"""claimcheck — verify an LLM's written claims against ground truth.

Language models embed quantitative assertions in prose, and those assertions
end up in documents people trust: reports, summaries, agent memory. Evaluation
frameworks compare a whole output to an expected answer. That does not help
when the output is a paragraph of mostly-correct prose containing one invented
statistic.

claimcheck extracts the individual assertions and checks each one against a
source of truth, then tells you *how* it failed: fabricated entity, wrong
value, or unverifiable.
"""
from .check import Checker, Finding, Report, Verdict
from .extract import (
    ENTITY_UPPER_SNAKE,
    TRADING_FIELDS,
    Claim,
    Extractor,
    FieldSpec,
    percent_or_fraction,
)
from .report import to_json, to_markdown
from .sources import (
    CallableSource,
    CsvSource,
    JsonSource,
    MultiSource,
    Record,
    SqliteSource,
)

__version__ = "0.1.0"

__all__ = [
    "Checker", "Finding", "Report", "Verdict",
    "Claim", "Extractor", "FieldSpec", "percent_or_fraction",
    "ENTITY_UPPER_SNAKE", "TRADING_FIELDS",
    "Record", "Source",
    "SqliteSource", "CsvSource", "JsonSource", "CallableSource", "MultiSource",
    "to_markdown", "to_json",
]

from .sources import Source  # noqa: E402  (re-exported for typing convenience)
