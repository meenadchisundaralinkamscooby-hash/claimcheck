"""The checker — match extracted claims against ground truth, and diagnose.

A boolean verified/unverified is not actionable. The operator's next move is
completely different depending on *why* a claim failed:

  INVENTED_ENTITY  the thing being described does not exist at all. The model
                   made up a name. This is the serious one.
  VALUE_MISMATCH   the entity is real but the numbers are wrong. Usually a
                   stale stat copied forward, sometimes a fabricated
                   improvement on a real result.
  UNVERIFIABLE     no entity name in the segment, so there is nothing to look
                   up. Not evidence of a problem -- evidence the checker
                   cannot reach it. Reported separately so it never inflates
                   the hallucination count.

Conflating these is what makes an auditor get ignored.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Sequence

from .extract import Claim, Extractor, FieldSpec
from .sources import Record, Source


class Verdict(str, Enum):
    VERIFIED = "VERIFIED"
    INVENTED_ENTITY = "INVENTED_ENTITY"
    VALUE_MISMATCH = "VALUE_MISMATCH"
    UNVERIFIABLE = "UNVERIFIABLE"
    ACCEPTED = "ACCEPTED"

    @property
    def is_problem(self) -> bool:
        return self in (Verdict.INVENTED_ENTITY, Verdict.VALUE_MISMATCH)


@dataclass
class Finding:
    claim: Claim
    verdict: Verdict
    detail: str = ""
    matched: Record | None = None
    nearest: Record | None = None

    def __str__(self) -> str:
        head = f"{self.verdict.value}: {self.claim.segment!r}"
        return f"{head}\n  {self.detail}" if self.detail else head


@dataclass
class Report:
    findings: list[Finding] = field(default_factory=list)
    records_checked: int = 0

    @property
    def problems(self) -> list[Finding]:
        return [f for f in self.findings if f.verdict.is_problem]

    @property
    def unverifiable(self) -> list[Finding]:
        return [f for f in self.findings if f.verdict is Verdict.UNVERIFIABLE]

    @property
    def ok(self) -> bool:
        """True when nothing needs a human. Unverifiable claims do not fail
        the run -- they are a coverage gap, not a detected falsehood."""
        return not self.problems

    def counts(self) -> dict[str, int]:
        out = {v.value: 0 for v in Verdict}
        for f in self.findings:
            out[f.verdict.value] += 1
        return out


def _within(claim_value: float, truth_value: float, tolerance: float) -> bool:
    return abs(truth_value - claim_value) <= tolerance


class Checker:
    def __init__(
        self,
        extractor: Extractor,
        source: Source,
        accepted: Sequence[str] = (),
    ):
        self.extractor = extractor
        self.source = source
        self.accepted = [a for a in accepted if a]
        self._tolerances = {f.name: f.tolerance for f in extractor.fields}

    # ── matching ────────────────────────────────────────────────────────
    def _matches(self, claim: Claim, record: Record) -> bool:
        """A record matches when every field the claim asserts is present in
        the record and within tolerance.

        Note the asymmetry: a record knowing *more* fields than the claim is
        fine, but a claim asserting a field the record does not know is NOT a
        match. Treating unknown as pass would let a fabricated profit factor
        ride along on a correct sample size.
        """
        for name, claimed in claim.values.items():
            truth = record.values.get(name)
            if truth is None:
                return False
            if not _within(claimed, truth, self._tolerances.get(name, 0.0)):
                return False
        return True

    def _entity_records(self, claim: Claim, records: Sequence[Record]) -> list[Record]:
        """Records whose name is referenced by the claim's entity tokens."""
        if not claim.entities:
            return []
        return [r for r in records if any(e in r.name for e in claim.entities)]

    def _diagnose(self, claim: Claim, records: Sequence[Record]) -> Finding:
        same_entity = self._entity_records(claim, records)

        if not claim.entities:
            return Finding(
                claim,
                Verdict.UNVERIFIABLE,
                "no entity name in segment -- cannot look up ground truth",
            )

        if not same_entity:
            return Finding(
                claim,
                Verdict.INVENTED_ENTITY,
                f"no ground-truth record for {list(claim.entities)} "
                f"-- name appears to be fabricated",
            )

        nearest = same_entity[0]
        diffs = []
        for name, claimed in sorted(claim.values.items()):
            truth = nearest.values.get(name)
            if truth is None:
                diffs.append(f"{name}: claimed {claimed}, ground truth does not track it")
            elif not _within(claimed, truth, self._tolerances.get(name, 0.0)):
                diffs.append(f"{name}: claimed {claimed}, actual {truth}")
        return Finding(
            claim,
            Verdict.VALUE_MISMATCH,
            f"{nearest.name} exists but " + "; ".join(diffs or ["values differ"]),
            nearest=nearest,
        )

    # ── public API ──────────────────────────────────────────────────────
    def check_text(self, text: str, source_name: str = "input") -> Report:
        return self.check_claims(self.extractor.extract(text, source_name))

    def check_claims(self, claims: Sequence[Claim]) -> Report:
        records = list(self.source.records())
        report = Report(records_checked=len(records))
        for claim in claims:
            if any(a in claim.segment for a in self.accepted):
                report.findings.append(
                    Finding(claim, Verdict.ACCEPTED,
                            "matches an operator-accepted entry")
                )
                continue
            hit = next((r for r in records if self._matches(claim, r)), None)
            if hit is not None:
                report.findings.append(
                    Finding(claim, Verdict.VERIFIED, matched=hit)
                )
            else:
                report.findings.append(self._diagnose(claim, records))
        return report
