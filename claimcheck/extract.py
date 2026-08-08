"""Claim extraction — pull quantitative assertions out of free prose.

The hard part is not finding numbers, it's deciding which numbers belong
together. A line like

    MR_A: n=120 WR 55% ; MR_B: n=300 WR 48%

contains two independent claims. Naively regexing the whole line pairs
n=120 with WR 48% and reports a mismatch against both real rows — a false
positive that trains the operator to ignore the report. Segment splitting
before extraction is what makes the checker trustworthy rather than noisy.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterator, Pattern

# Separators that delimit independent assertions within a block of prose.
# Sentence boundaries are included so "... n=50. Meanwhile ... WR 60%." splits.
DEFAULT_SPLIT = r"[;·|]|\bvs\b|(?<=[.!?])\s+"

# Lines that are structurally their own item, not a continuation of the
# previous one: list bullets, ordered items, headings, table rows, quotes.
# These must stay hard boundaries or adjacent bullets would merge and
# cross-pair -- the same class of bug as an unsplit multi-stat line.
STRUCTURAL_LINE = re.compile(r"^\s*(?:[-*+]\s|\d+[.)]\s|#{1,6}\s|\||>)")


def unwrap(text: str) -> list[str]:
    """Rejoin soft-wrapped prose into logical blocks.

    Markdown hard-wraps paragraphs at fixed widths, so a single claim
    routinely straddles a line break:

        The strongest configuration is MR_RSI_CAP_V4 at n=75,
        WR 68%, PF 3.32 -- promote it.

    Extracting per physical line separates the entity name from its stats,
    and the claim silently degrades to UNVERIFIABLE -- the checker misses
    exactly the fabrication it exists to catch. Blank lines and structural
    lines end a block; everything else is a continuation.
    """
    blocks: list[str] = []
    current: list[str] = []

    def flush() -> None:
        if current:
            blocks.append(" ".join(current).strip())
            current.clear()

    for line in text.splitlines():
        if not line.strip():
            flush()
            continue
        if STRUCTURAL_LINE.match(line):
            flush()
            current.append(line.strip())
            continue
        current.append(line.strip())
    flush()
    return [b for b in blocks if b]


@dataclass(frozen=True)
class FieldSpec:
    """How to find one numeric field, and how much drift is acceptable.

    pattern:   regex with one or more capture groups; the first non-None
               group is used, so alternation like `n=(\\d+)|(\\d+) trades`
               works without separate specs.
    tolerance: absolute tolerance when comparing to ground truth.
    scale:     optional callable applied to the parsed value, e.g. turning
               "55%" into 0.55. Applied before comparison.
    """

    name: str
    pattern: Pattern[str]
    tolerance: float
    scale: object = None

    def parse(self, segment: str) -> float | None:
        m = self.pattern.search(segment)
        if not m:
            return None
        raw = next((g for g in m.groups() if g is not None), None)
        if raw is None:
            return None
        # Prose ends in periods, and a greedy numeric class happily swallows
        # them ("PF 3.32." -> "3.32."). Left unhandled, float() raises and the
        # field disappears silently, which is the worst kind of failure here:
        # a claim quietly stops being checked. Strip trailing separators.
        raw = raw.rstrip(".,;:")
        try:
            value = float(raw)
        except ValueError:
            return None
        return self.scale(value) if callable(self.scale) else value


@dataclass(frozen=True)
class Claim:
    """A stat-bearing segment of prose and the values asserted in it."""

    source: str
    segment: str
    values: dict[str, float]
    entities: tuple[str, ...] = ()

    def __str__(self) -> str:
        vals = " ".join(f"{k}={v}" for k, v in sorted(self.values.items()))
        return f"[{self.source}] {self.segment!r} -> {vals}"


@dataclass
class Extractor:
    """Config-driven claim extractor.

    min_fields guards against treating an incidental number as an assertion.
    Two independent stats in one segment is a strong signal of a real claim;
    one number is usually prose ("we ran 3 experiments").
    """

    fields: list[FieldSpec]
    min_fields: int = 2
    split_pattern: str = DEFAULT_SPLIT
    entity_pattern: Pattern[str] | None = None
    _split_re: Pattern[str] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        if self.min_fields < 1:
            raise ValueError("min_fields must be >= 1")
        if not self.fields:
            raise ValueError("at least one FieldSpec is required")
        self._split_re = re.compile(self.split_pattern)

    def _split_by_entity(self, segment: str) -> list[str]:
        """Ensure one segment never covers two different entities.

        Unwrapping soft line breaks can merge two adjacent assertions that
        had no punctuation between them:

            MR_REAL: n=476 WR 52%
            MR_PHANTOM: n=75 WR 68%

        Merged, the first entity's numbers satisfy the match and the second
        entity's fabricated numbers are silently absorbed -- the checker
        reports VERIFIED and the hallucination survives. That is strictly
        worse than a false positive, so segmentation is entity-aware: cut
        before every entity after the first.
        """
        if self.entity_pattern is None:
            return [segment]
        starts = [m.start() for m in self.entity_pattern.finditer(segment)]
        names = {m.group(0) for m in self.entity_pattern.finditer(segment)}
        if len(names) < 2 or len(starts) < 2:
            return [segment]
        pieces = []
        for i, start in enumerate(starts):
            end = starts[i + 1] if i + 1 < len(starts) else len(segment)
            if i == 0 and start > 0:
                # keep any leading prose with the first entity
                pieces.append(segment[:end])
            else:
                pieces.append(segment[start:end])
        return [p for p in pieces if p.strip()]

    def segments(self, text: str) -> Iterator[str]:
        for block in unwrap(text):
            for seg in self._split_re.split(block):
                if not seg or not seg.strip():
                    continue
                for piece in self._split_by_entity(seg.strip()):
                    if piece.strip():
                        yield piece.strip()

    def extract(self, text: str, source: str = "input") -> list[Claim]:
        claims = []
        for seg in self.segments(text):
            values = {}
            for spec in self.fields:
                got = spec.parse(seg)
                if got is not None:
                    values[spec.name] = got
            if len(values) < self.min_fields:
                continue
            entities: tuple[str, ...] = ()
            if self.entity_pattern is not None:
                entities = tuple(dict.fromkeys(self.entity_pattern.findall(seg)))
            claims.append(
                Claim(source=source, segment=seg[:200], values=values,
                      entities=entities)
            )
        return claims


def percent_or_fraction(value: float) -> float:
    """Normalize a rate written either as 55 (percent) or 0.55 (fraction).

    The 1.5 threshold is deliberate: a win rate of 1.2 is ambiguous in
    principle but in practice always means 1.2%, while 0.55 always means a
    fraction. Rates above 1.5 are therefore percentages.
    """
    return value / 100 if value > 1.5 else value


# ── A ready-made spec for the case this was extracted from: backtest stats.
# Kept here as a worked example of the config surface, not as a core concept.
_NUM = r"\d+(?:\.\d+)?"  # never trails a bare '.', so sentence-final periods
                         # are not absorbed into the captured number

TRADING_FIELDS = [
    FieldSpec("total", re.compile(r"\bn\s*=\s*(\d+)|\b(\d{2,6})\s+trades\b", re.I), 2),
    FieldSpec(
        "win_rate",
        re.compile(rf"\bWR[\s=:]*({_NUM})\s*%|({_NUM})\s*%\s*WR|\bwr\s*=\s*(0?\.\d+)", re.I),
        0.007,
        percent_or_fraction,
    ),
    FieldSpec("expectancy",
              re.compile(rf"\bexp(?:ectancy)?[\s=:+]*([+-]?{_NUM})", re.I), 0.02),
    FieldSpec("profit_factor",
              re.compile(rf"\b(?:PF|profit_factor)[\s=:]*({_NUM})", re.I), 0.06),
]

ENTITY_UPPER_SNAKE = re.compile(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9.]+)+\b")
