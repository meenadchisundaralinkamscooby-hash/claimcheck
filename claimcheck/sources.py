"""Ground-truth sources — where the real numbers live.

A source yields Record objects: a name plus whatever numeric fields it knows.
Anything that can produce that shape can be a source, which keeps the checker
independent of how the truth happens to be stored.
"""
from __future__ import annotations

import csv
import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Sequence


@dataclass(frozen=True)
class Record:
    """One row of ground truth. `values` holds only fields actually known;
    a None-valued field is treated as unknown, never as zero."""

    name: str
    values: dict[str, float]

    def __str__(self) -> str:
        vals = " ".join(f"{k}={v}" for k, v in sorted(self.values.items()))
        return f"{self.name}: {vals}"


def _clean(mapping: dict) -> dict[str, float]:
    out: dict[str, float] = {}
    for key, raw in mapping.items():
        if raw is None or raw == "":
            continue
        try:
            out[key] = float(raw)
        except (TypeError, ValueError):
            continue
    return out


class Source:
    """Base class. Subclasses implement records()."""

    def records(self) -> Sequence[Record]:  # pragma: no cover - interface
        raise NotImplementedError


class SqliteSource(Source):
    """Rows from one or more SQL queries.

    Each query must select the name column first, then numeric fields. Field
    names come from the cursor description, so `SELECT label, total, wr ...`
    yields fields named total and wr. Multiple queries are unioned, which is
    how a schema with separate `experiments` and `candidates` tables gets
    checked as one corpus.
    """

    def __init__(self, path: str | Path, queries: Iterable[str]):
        self.path = str(path)
        self.queries = list(queries)
        if not self.queries:
            raise ValueError("SqliteSource needs at least one query")

    def records(self) -> list[Record]:
        out: list[Record] = []
        conn = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True)
        try:
            for query in self.queries:
                cur = conn.execute(query)
                cols = [c[0] for c in cur.description]
                if len(cols) < 2:
                    raise ValueError(
                        f"query must select a name column plus at least one "
                        f"numeric field: {query!r}"
                    )
                for row in cur.fetchall():
                    out.append(
                        Record(name=str(row[0]),
                               values=_clean(dict(zip(cols[1:], row[1:]))))
                    )
        finally:
            conn.close()
        return out


class CsvSource(Source):
    """Rows from a CSV. `name_column` identifies the entity; every other
    column is treated as a numeric field where parseable."""

    def __init__(self, path: str | Path, name_column: str):
        self.path = Path(path)
        self.name_column = name_column

    def records(self) -> list[Record]:
        out: list[Record] = []
        with self.path.open(newline="") as fh:
            reader = csv.DictReader(fh)
            if reader.fieldnames is None or self.name_column not in reader.fieldnames:
                raise ValueError(
                    f"CSV has no column {self.name_column!r} "
                    f"(found: {reader.fieldnames})"
                )
            for row in reader:
                name = row.pop(self.name_column)
                out.append(Record(name=str(name), values=_clean(row)))
        return out


class JsonSource(Source):
    """Rows from a JSON list of objects."""

    def __init__(self, path: str | Path, name_key: str):
        self.path = Path(path)
        self.name_key = name_key

    def records(self) -> list[Record]:
        data = json.loads(self.path.read_text())
        if not isinstance(data, list):
            raise ValueError("JsonSource expects a top-level list of objects")
        out = []
        for item in data:
            fields = dict(item)
            name = fields.pop(self.name_key, "<unnamed>")
            out.append(Record(name=str(name), values=_clean(fields)))
        return out


class CallableSource(Source):
    """Escape hatch: any function returning Records.

    This is what makes derived truth checkable. Some claims are about facts
    that exist nowhere as a stored row -- a live trading record computed from
    a trade log, an aggregate over an API. Without this, those claims are
    permanently unverifiable and the report is quietly incomplete.
    """

    def __init__(self, fn: Callable[[], Iterable[Record]]):
        self.fn = fn

    def records(self) -> list[Record]:
        return list(self.fn())


class MultiSource(Source):
    """Union of several sources, checked as one corpus.

    Failures are not swallowed: if a source raises, the caller finds out.
    A silently-empty truth source would make every claim look invented,
    which is the most dangerous possible failure for this tool.
    """

    def __init__(self, *sources: Source):
        self.sources = list(sources)

    def records(self) -> list[Record]:
        out: list[Record] = []
        for src in self.sources:
            out.extend(src.records())
        return out
